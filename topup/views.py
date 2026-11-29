from functools import wraps
import json
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.models import get_setting
from providers.card_provider import CardProviderError, TheSieuReCardProvider

from .forms import ALLOWED_CARD_AMOUNTS, CardTopupForm
from .models import CardTopup, encrypt_card_code, mask_card_code
from .services import get_card_provider, process_card_result

logger = logging.getLogger(__name__)

try:
    from django_ratelimit.decorators import ratelimit
except ImportError:
    def ratelimit(key="user", rate="10/h", method="POST", block=False):
        """Lightweight cache-based fallback when django-ratelimit is unavailable."""
        count_str, period_str = rate.split("/")
        limit = int(count_str)
        if period_str.endswith("m"):
            timeout = int(period_str[:-1] or 1) * 60
        elif period_str.endswith("h"):
            timeout = int(period_str[:-1] or 1) * 3600
        else:
            timeout = 3600

        def decorator(view_func):
            @wraps(view_func)
            def _wrapped(request, *args, **kwargs):
                request.limited = False
                if request.method == method:
                    if key == "user" and getattr(request, "user", None) and request.user.is_authenticated:
                        raw_key = f"u:{request.user.pk}"
                    else:
                        xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
                        raw_key = xff.split(",")[0].strip() if xff else (request.META.get("REMOTE_ADDR", "") or "0.0.0.0")
                    cache_key = f"rl:{view_func.__name__}:{raw_key}"
                    current = cache.get(cache_key, 0)
                    if current >= limit:
                        request.limited = True
                    else:
                        cache.set(cache_key, current + 1, timeout=timeout)
                return view_func(request, *args, **kwargs)

            return _wrapped

        return decorator


@login_required
@require_GET
def topup_index_view(request):
    return redirect("topup:card")


@login_required
@require_http_methods(["GET", "POST"])
@ratelimit(key="user", rate="10/h", method="POST", block=False)
def card_topup_view(request):
    if request.method == "POST":
        if getattr(request, "limited", False):
            messages.error(
                request,
                "Bạn đã gửi quá 10 thẻ trong 1 giờ. Vui lòng thử lại sau.",
            )
            return render(
                request,
                "topup/card.html",
                {
                    "form": CardTopupForm(request.POST),
                    "telco_choices": CardTopup.Telco.choices,
                    "amount_choices": ALLOWED_CARD_AMOUNTS,
                },
                status=429,
            )

        form = CardTopupForm(request.POST)
        if form.is_valid():
            telco = form.cleaned_data["telco"]
            declared_amount = form.cleaned_data["declared_amount"]
            serial = form.cleaned_data["serial"]
            raw_code = form.cleaned_data["code"]

            # Create and commit PENDING record before calling external provider
            topup = CardTopup.objects.create(
                user=request.user,
                telco=telco,
                declared_amount=declared_amount,
                serial=serial,
                encrypted_code=encrypt_card_code(raw_code),
                masked_code=mask_card_code(raw_code),
                status=CardTopup.Status.PENDING,
            )

            provider = get_card_provider()
            try:
                result = provider.submit_card(
                    telco=telco,
                    code=raw_code,
                    serial=serial,
                    amount=declared_amount,
                    request_id=str(topup.request_id),
                )
            except CardProviderError as exc:
                process_card_result(
                    request_id=topup.request_id,
                    status=CardTopup.Status.FAILED,
                    real_amount=0,
                    credited_amount=0,
                    provider_response={"error": str(exc)},
                    message=str(exc),
                )
                messages.error(request, f"Không thể gửi thẻ: {exc}")
                return redirect("topup:card")

            if result.get("status") != CardTopup.Status.PENDING:
                updated = process_card_result(
                    request_id=topup.request_id,
                    status=result["status"],
                    real_amount=result.get("real_amount"),
                    credited_amount=result.get("credited_amount"),
                    provider_response=result.get("raw") or {},
                    message=result.get("message") or "",
                    fee_percent=result.get("fee_percent"),
                    fee_amount=result.get("fee_amount"),
                )
                if updated and updated.status in (
                    CardTopup.Status.SUCCESS,
                    CardTopup.Status.WRONG_AMOUNT,
                ):
                    credited = updated.credited_amount or 0
                    messages.success(
                        request,
                        f"Nạp thẻ thành công! Tài khoản đã được cộng {credited:,}đ.",
                    )
                else:
                    msg = (updated.provider_message if updated else "") or "Thẻ không hợp lệ hoặc đã được sử dụng."
                    messages.error(request, f"Nạp thẻ thất bại: {msg}")
            else:
                if result.get("message") or result.get("raw"):
                    topup.provider_message = result.get("message") or ""
                    topup.provider_response = result.get("raw") or {}
                    topup.save(update_fields=["provider_message", "provider_response", "updated_at"])
                messages.info(
                    request,
                    "Thẻ đã được gửi và đang chờ xử lý. Hệ thống sẽ tự động cộng tiền sau khi xác nhận.",
                )

            return redirect("topup:history")
    else:
        form = CardTopupForm()

    return render(
        request,
        "topup/card.html",
        {
            "form": form,
            "telco_choices": CardTopup.Telco.choices,
            "amount_choices": ALLOWED_CARD_AMOUNTS,
        },
    )


@login_required
@require_GET
def bank_topup_view(request):
    discord_contact = get_setting("discord_contact", "@thangtgm")
    return render(
        request,
        "topup/bank.html",
        {
            "discord_contact": discord_contact,
        },
    )


@login_required
@require_GET
def topup_history_view(request):
    qs = CardTopup.objects.filter(user=request.user).order_by("-created_at", "-id")
    paginator = Paginator(qs, 20)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)
    has_pending = any(item.status == CardTopup.Status.PENDING for item in page_obj.object_list)
    return render(
        request,
        "topup/history.html",
        {
            "page_obj": page_obj,
            "has_pending": has_pending,
        },
    )


@csrf_exempt
@require_POST
def card_callback_view(request):
    payload: dict = {}
    content_type = (request.content_type or "").lower()
    if "application/json" in content_type:
        try:
            body_text = request.body.decode("utf-8") if request.body else "{}"
            parsed_json = json.loads(body_text)
            if isinstance(parsed_json, dict):
                payload = parsed_json
        except (UnicodeDecodeError, json.JSONDecodeError):
            return JsonResponse({"ok": False, "error": "invalid_json"}, status=400)
    else:
        payload = request.POST.dict() or request.GET.dict()

    provider = get_card_provider()
    if not provider.verify_callback(payload):
        logger.warning("Invalid card callback signature for request_id=%s", payload.get("request_id"))
        return JsonResponse({"ok": False, "error": "invalid_signature"}, status=403)

    request_id = payload.get("request_id")
    if not request_id:
        return JsonResponse({"ok": False, "error": "missing_request_id"}, status=400)

    try:
        parsed = TheSieuReCardProvider.parse_response(payload)
    except CardProviderError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)

    topup = process_card_result(
        request_id=request_id,
        status=parsed["status"],
        real_amount=parsed.get("real_amount"),
        credited_amount=parsed.get("credited_amount"),
        provider_response=parsed.get("raw") or {},
        message=parsed.get("message") or "",
        fee_percent=parsed.get("fee_percent"),
        fee_amount=parsed.get("fee_amount"),
    )
    if topup is None:
        return JsonResponse({"ok": False, "error": "not_found"}, status=404)

    return JsonResponse({"ok": True, "status": topup.status}, status=200)
