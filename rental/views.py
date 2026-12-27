import time
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.paginator import Paginator
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from core.models import get_bool_setting, get_int_setting

from .models import PhoneRental
from .services import (
    MAX_PENDING_RENTALS,
    RentalError,
    cancel_rental,
    check_rental_status,
    finish_rental,
    get_availability,
    get_roblox_countries,
    rent_number,
)


def _get_client_ip(request) -> str:
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "") or "0.0.0.0"


try:
    from django_ratelimit.decorators import ratelimit
except ImportError:
    def ratelimit(key="ip", rate="10/m", method="POST", block=False):
        """Lightweight cache-based fallback with fixed-window buckets when django-ratelimit is unavailable."""
        count_str, period_str = rate.split("/")
        limit = int(count_str)
        if period_str.endswith("s"):
            window_size = int(period_str[:-1] or 1)
        elif period_str.endswith("m"):
            window_size = int(period_str[:-1] or 1) * 60
        elif period_str.endswith("h"):
            window_size = int(period_str[:-1] or 1) * 3600
        else:
            window_size = 60

        def decorator(view_func):
            @wraps(view_func)
            def _wrapped(request, *args, **kwargs):
                request.limited = False
                if request.method == method:
                    if key == "user" and getattr(request, "user", None) and request.user.is_authenticated:
                        raw_key = f"u:{request.user.pk}"
                    else:
                        raw_key = f"ip:{_get_client_ip(request)}"
                    # Use fixed-window time bucket to prevent sliding TTL lockup
                    bucket = int(time.time() // window_size)
                    cache_key = f"rl:{view_func.__name__}:{raw_key}:{bucket}"
                    current = cache.get(cache_key, 0)
                    if current >= limit:
                        request.limited = True
                    else:
                        cache.set(cache_key, current + 1, timeout=window_size + 5)
                return view_func(request, *args, **kwargs)

            return _wrapped

        return decorator


def _remaining_seconds(rental: PhoneRental) -> int:
    if rental.status != PhoneRental.Status.PENDING or not rental.expires_at:
        return 0
    delta = (rental.expires_at - timezone.now()).total_seconds()
    return max(0, int(delta))


@login_required
@ratelimit(key="user", rate="10/m", method="POST", block=False)
def rent_view(request):
    if request.method == "POST":
        if getattr(request, "limited", False):
            messages.error(request, "Bạn thao tác quá nhanh. Vui lòng thử lại sau ít phút.")
            return redirect("rental:rent")

        mode = request.POST.get("mode", "smart")
        country = request.POST.get("country", "")

        try:
            rental = rent_number(request.user, mode=mode, country=country)
        except RentalError as exc:
            messages.error(request, str(exc))
            return redirect("rental:rent")

        messages.success(
            request,
            f"Thuê số {rental.display_phone or rental.phone} ({rental.country_display}) thành công! Đang chờ mã OTP.",
        )
        return redirect("rental:detail", pk=rental.pk)

    rent_price_vnd = get_int_setting("rent_price_vnd", 30000)
    maintenance_mode = get_bool_setting("maintenance_mode", False)
    countries = get_roblox_countries()
    availability = get_availability()
    active_rentals = PhoneRental.objects.filter(
        user=request.user,
        status__in=[PhoneRental.Status.PENDING, PhoneRental.Status.RECEIVED],
    ).order_by("-created_at")

    return render(
        request,
        "rental/rent.html",
        {
            "rent_price_vnd": rent_price_vnd,
            "maintenance_mode": maintenance_mode,
            "countries": countries,
            "availability": availability,
            "active_rentals": active_rentals,
            "max_pending": MAX_PENDING_RENTALS,
        },
    )


@login_required
@require_GET
def detail_view(request, pk: int):
    try:
        rental = check_rental_status(pk, user=request.user)
    except PhoneRental.DoesNotExist as exc:
        raise Http404("Không tìm thấy đơn thuê số.") from exc

    return render(
        request,
        "rental/detail.html",
        {
            "rental": rental,
            "remaining_seconds": _remaining_seconds(rental),
        },
    )


@login_required
@require_POST
def finish_view(request, pk: int):
    try:
        rental = finish_rental(pk, request.user)
    except PhoneRental.DoesNotExist as exc:
        raise Http404("Không tìm thấy đơn thuê số.") from exc
    except RentalError as exc:
        messages.error(request, str(exc))
        return redirect("rental:detail", pk=pk)

    messages.success(request, f"Đã hoàn tất đơn thuê số {rental.phone}.")
    return redirect("rental:detail", pk=rental.pk)


@login_required
@require_POST
def cancel_view(request, pk: int):
    try:
        rental = cancel_rental(pk, request.user)
    except PhoneRental.DoesNotExist as exc:
        raise Http404("Không tìm thấy đơn thuê số.") from exc
    except RentalError as exc:
        messages.error(request, str(exc))
        return redirect("rental:detail", pk=pk)

    messages.success(
        request,
        f"Đã hủy đơn #{rental.pk} và hoàn {rental.price_charged:,}đ vào ví của bạn.",
    )
    return redirect("rental:rent")


@login_required
@require_GET
def history_view(request):
    rentals_qs = PhoneRental.objects.filter(user=request.user).order_by("-created_at", "-id")
    paginator = Paginator(rentals_qs, 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "rental/history.html",
        {
            "page_obj": page_obj,
        },
    )


@login_required
@require_GET
@ratelimit(key="user", rate="120/m", method="GET", block=False)
def api_rental_status_view(request, pk: int):
    if getattr(request, "limited", False):
        return JsonResponse(
            {"error": "Quá nhiều yêu cầu kiểm tra trạng thái."},
            status=429,
        )

    get_object_or_404(PhoneRental, pk=pk, user=request.user)
    rental = check_rental_status(pk, user=request.user)

    status_display = rental.get_status_display()
    if rental.sms_code or rental.status in (PhoneRental.Status.RECEIVED, PhoneRental.Status.FINISHED):
        status_display = "Đã nhận mã - Đơn thành công"

    return JsonResponse(
        {
            "status": rental.status,
            "status_display": status_display,
            "country": rental.country,
            "country_display": rental.country_display,
            "phone": rental.phone,
            "display_phone": rental.display_phone,
            "sms_code": rental.sms_code,
            "sms_text": rental.sms_text,
            "remaining_seconds": _remaining_seconds(rental),
        }
    )
