import csv
import secrets
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import user_passes_test
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core.models import get_bool_setting, get_int_setting, get_setting, set_setting
from wallet.models import Transaction
from wallet.services import InsufficientBalanceError, apply as wallet_apply

from .forms import AdjustBalanceForm, LockUserForm, SiteSettingsForm
from .models import AuditLog, log_action

User = get_user_model()

staff_required = user_passes_test(
    lambda u: u.is_authenticated and u.is_staff,
    login_url="/login/",
)


def _get_card_topup_model():
    try:
        from topup.models import CardTopup

        return CardTopup
    except Exception:
        return None


def _get_phone_rental_model():
    try:
        from rental.models import PhoneRental

        return PhoneRental
    except Exception:
        return None


def _fetch_fivesim_profile() -> tuple[dict | None, str | None]:
    try:
        from providers.fivesim import FiveSimClient

        client = FiveSimClient()
        return client.profile(), None
    except ImportError:
        return None, "Module providers.fivesim chưa được cài đặt."
    except Exception as exc:
        return None, str(exc)


def _decrypt_card_code(card) -> str:
    for attr in ("raw_code", "decrypt_code", "get_code", "get_decrypted_code"):
        val = getattr(card, attr, None)
        if callable(val):
            return val()
        if isinstance(val, str) and val:
            return val
    if hasattr(card, "code") and isinstance(card.code, str):
        return card.code
    encrypted = getattr(card, "encrypted_code", "")
    if not encrypted:
        return ""
    try:
        from topup.models import decrypt_card_code

        return decrypt_card_code(encrypted)
    except Exception:
        return ""


@staff_required
def dashboard_view(request):
    now = timezone.localtime(timezone.now())
    today = now.date()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    total_users = User.objects.count()
    total_balance = User.objects.aggregate(total=Sum("balance"))["total"] or 0

    topup_types = [Transaction.Type.TOPUP_CARD, Transaction.Type.TOPUP_MANUAL]
    today_topup_revenue = (
        Transaction.objects.filter(
            type__in=topup_types,
            amount__gt=0,
            created_at__date=today,
        ).aggregate(total=Sum("amount"))["total"]
        or 0
    )
    month_topup_revenue = (
        Transaction.objects.filter(
            type__in=topup_types,
            amount__gt=0,
            created_at__gte=month_start,
        ).aggregate(total=Sum("amount"))["total"]
        or 0
    )

    rent_price_vnd = get_int_setting("rent_price_vnd", 30000)
    rub_to_vnd_rate = get_int_setting("rub_to_vnd_rate", 350)
    low_balance_alert = get_int_setting("fivesim_low_balance_alert", 100)

    today_rentals_count = 0
    today_profit_vnd = 0
    month_profit_vnd = 0
    PhoneRental = _get_phone_rental_model()
    if PhoneRental is not None:
        try:
            today_rentals_count = PhoneRental.objects.filter(created_at__date=today).count()
            success_statuses = ["RECEIVED", "FINISHED"]

            today_success_qs = PhoneRental.objects.filter(
                created_at__date=today,
                status__in=success_statuses,
            )
            today_success_count = today_success_qs.count()
            today_cost_rub = today_success_qs.aggregate(total=Sum("cost_rub"))["total"] or Decimal("0")
            today_profit_vnd = int(
                today_success_count * rent_price_vnd - float(today_cost_rub) * rub_to_vnd_rate
            )

            month_success_qs = PhoneRental.objects.filter(
                created_at__gte=month_start,
                status__in=success_statuses,
            )
            month_success_count = month_success_qs.count()
            month_cost_rub = month_success_qs.aggregate(total=Sum("cost_rub"))["total"] or Decimal("0")
            month_profit_vnd = int(
                month_success_count * rent_price_vnd - float(month_cost_rub) * rub_to_vnd_rate
            )
        except Exception:
            pass

    pending_cards_count = 0
    CardTopup = _get_card_topup_model()
    if CardTopup is not None:
        try:
            pending_cards_count = CardTopup.objects.filter(status="PENDING").count()
        except Exception:
            pass

    fivesim_profile, fivesim_error = _fetch_fivesim_profile()
    fivesim_balance = None
    fivesim_is_low = False
    if fivesim_profile is not None:
        try:
            fivesim_balance = float(fivesim_profile.get("balance", 0))
            fivesim_is_low = fivesim_balance < low_balance_alert
        except (TypeError, ValueError):
            fivesim_balance = None

    recent_logs = AuditLog.objects.select_related("admin", "target_user")[:10]

    return render(
        request,
        "manage_panel/dashboard.html",
        {
            "active_tab": "dashboard",
            "total_users": total_users,
            "total_balance": total_balance,
            "today_topup_revenue": today_topup_revenue,
            "month_topup_revenue": month_topup_revenue,
            "today_rentals_count": today_rentals_count,
            "pending_cards_count": pending_cards_count,
            "today_profit_vnd": today_profit_vnd,
            "month_profit_vnd": month_profit_vnd,
            "fivesim_balance": fivesim_balance,
            "fivesim_is_low": fivesim_is_low,
            "fivesim_error": fivesim_error,
            "low_balance_alert": low_balance_alert,
            "recent_logs": recent_logs,
        },
    )


@staff_required
def users_list_view(request):
    q = (request.GET.get("q") or "").strip()
    locked_filter = (request.GET.get("is_locked") or "").strip()

    users_qs = User.objects.all().order_by("-date_joined", "-id")
    if q:
        users_qs = users_qs.filter(username__icontains=q)
    if locked_filter == "1":
        users_qs = users_qs.filter(is_locked=True)
    elif locked_filter == "0":
        users_qs = users_qs.filter(is_locked=False)

    paginator = Paginator(users_qs, 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "manage_panel/users.html",
        {
            "active_tab": "users",
            "page_obj": page_obj,
            "q": q,
            "locked_filter": locked_filter,
        },
    )


@staff_required
def user_detail_view(request, pk: int):
    target_user = get_object_or_404(User, pk=pk)

    reset_pw_banner = None
    session_pw = request.session.get("manage_reset_pw")
    if session_pw and session_pw.get("user_id") == target_user.pk:
        reset_pw_banner = session_pw
        del request.session["manage_reset_pw"]

    recent_transactions = target_user.transactions.select_related("created_by")[:20]

    recent_cards = []
    CardTopup = _get_card_topup_model()
    if CardTopup is not None:
        try:
            recent_cards = list(CardTopup.objects.filter(user=target_user).order_by("-created_at")[:10])
        except Exception:
            recent_cards = []

    recent_rentals = []
    PhoneRental = _get_phone_rental_model()
    if PhoneRental is not None:
        try:
            recent_rentals = list(PhoneRental.objects.filter(user=target_user).order_by("-created_at")[:10])
        except Exception:
            recent_rentals = []

    return render(
        request,
        "manage_panel/user_detail.html",
        {
            "active_tab": "users",
            "target_user": target_user,
            "reset_pw_banner": reset_pw_banner,
            "lock_form": LockUserForm(initial={"locked_reason": target_user.locked_reason}),
            "adjust_form": AdjustBalanceForm(),
            "recent_transactions": recent_transactions,
            "recent_cards": recent_cards,
            "recent_rentals": recent_rentals,
        },
    )


@staff_required
@require_POST
def user_lock_toggle_view(request, pk: int):
    target_user = get_object_or_404(User, pk=pk)
    if target_user.pk == request.user.pk:
        messages.error(request, "Không thể tự khóa tài khoản của chính bạn.")
        return redirect("manage_panel:user_detail", pk=pk)

    form = LockUserForm(request.POST)
    reason = ""
    if form.is_valid():
        reason = form.cleaned_data.get("locked_reason", "").strip()

    if target_user.is_locked:
        target_user.is_locked = False
        target_user.locked_reason = ""
        target_user.save(update_fields=["is_locked", "locked_reason"])
        log_action(request, AuditLog.Action.UNLOCK_USER, target_user=target_user, detail="Mở khóa tài khoản")
        messages.success(request, f"Đã mở khóa tài khoản {target_user.username}.")
    else:
        target_user.is_locked = True
        target_user.locked_reason = reason or "Vi phạm quy định hệ thống."
        target_user.save(update_fields=["is_locked", "locked_reason"])
        log_action(
            request,
            AuditLog.Action.LOCK_USER,
            target_user=target_user,
            detail=f"Lý do: {target_user.locked_reason}",
        )
        messages.warning(request, f"Đã khóa tài khoản {target_user.username}.")

    return redirect("manage_panel:user_detail", pk=pk)


@staff_required
@require_POST
def user_adjust_balance_view(request, pk: int):
    target_user = get_object_or_404(User, pk=pk)
    form = AdjustBalanceForm(request.POST)
    if not form.is_valid():
        for field_errors in form.errors.values():
            for err in field_errors:
                messages.error(request, err)
        return redirect("manage_panel:user_detail", pk=pk)

    amount = form.cleaned_data["amount"]
    is_bank_topup = form.cleaned_data["is_bank_topup"]
    note = form.cleaned_data["note"]

    tx_type = (
        Transaction.Type.TOPUP_MANUAL
        if amount > 0 and is_bank_topup
        else Transaction.Type.ADMIN_ADJUST
    )

    try:
        tx = wallet_apply(
            target_user,
            amount=amount,
            tx_type=tx_type,
            ref_type="AdminAdjust",
            ref_id=str(request.user.pk),
            note=note,
            created_by=request.user,
        )
    except InsufficientBalanceError as exc:
        messages.error(request, str(exc))
        return redirect("manage_panel:user_detail", pk=pk)

    log_action(
        request,
        AuditLog.Action.ADJUST_BALANCE,
        target_user=target_user,
        detail=f"Loại={tx_type}, Số tiền={amount:+d}đ, Số dư sau={tx.balance_after}đ, Ghi chú={note}",
    )
    messages.success(
        request,
        f"Đã điều chỉnh {amount:+,}đ cho {target_user.username}. Số dư mới: {tx.balance_after:,}đ.",
    )
    return redirect("manage_panel:user_detail", pk=pk)


@staff_required
@require_POST
def user_reset_password_view(request, pk: int):
    target_user = get_object_or_404(User, pk=pk)
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789!@#$%"
    temp_pw = "".join(secrets.choice(alphabet) for _ in range(12))

    target_user.set_password(temp_pw)
    target_user.must_change_password = True
    target_user.save(update_fields=["password", "must_change_password"])

    request.session["manage_reset_pw"] = {
        "user_id": target_user.pk,
        "username": target_user.username,
        "password": temp_pw,
    }
    log_action(
        request,
        AuditLog.Action.RESET_PASSWORD,
        target_user=target_user,
        detail="Đặt lại mật khẩu tạm thời (must_change_password=True)",
    )
    messages.success(request, f"Đã đặt lại mật khẩu tạm cho {target_user.username}.")
    return redirect("manage_panel:user_detail", pk=pk)


@staff_required
def transactions_list_view(request):
    username = (request.GET.get("username") or "").strip()
    tx_type = (request.GET.get("type") or "").strip()
    date_from_str = (request.GET.get("date_from") or "").strip()
    date_to_str = (request.GET.get("date_to") or "").strip()

    qs = Transaction.objects.select_related("user", "created_by").order_by("-created_at", "-id")
    if username:
        qs = qs.filter(user__username__icontains=username)
    if tx_type:
        qs = qs.filter(type=tx_type)
    if date_from_str:
        parsed_from = parse_date(date_from_str)
        if parsed_from:
            qs = qs.filter(created_at__date__gte=parsed_from)
    if date_to_str:
        parsed_to = parse_date(date_to_str)
        if parsed_to:
            qs = qs.filter(created_at__date__lte=parsed_to)

    if request.GET.get("export") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
        response["Content-Disposition"] = 'attachment; filename="transactions.csv"'
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow(
            ["ID", "Thời gian", "Người dùng", "Loại", "Số tiền (VNĐ)", "Số dư sau (VNĐ)", "Tham chiếu", "Ghi chú", "Người tạo"]
        )
        for tx in qs.iterator(chunk_size=500):
            writer.writerow(
                [
                    tx.id,
                    timezone.localtime(tx.created_at).strftime("%Y-%m-%d %H:%M:%S"),
                    tx.user.username,
                    tx.get_type_display(),
                    tx.amount,
                    tx.balance_after,
                    f"{tx.ref_type}#{tx.ref_id}" if (tx.ref_type or tx.ref_id) else "",
                    tx.note,
                    tx.created_by.username if tx.created_by else "",
                ]
            )
        return response

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "manage_panel/transactions.html",
        {
            "active_tab": "transactions",
            "page_obj": page_obj,
            "tx_types": Transaction.Type.choices,
            "filters": {
                "username": username,
                "type": tx_type,
                "date_from": date_from_str,
                "date_to": date_to_str,
            },
        },
    )


@staff_required
def cards_list_view(request):
    status_filter = (request.GET.get("status") or "").strip()
    username = (request.GET.get("username") or "").strip()

    CardTopup = _get_card_topup_model()
    page_obj = None
    module_ready = CardTopup is not None

    if CardTopup is not None:
        try:
            qs = CardTopup.objects.select_related("user").order_by("-created_at", "-id")
            if status_filter:
                qs = qs.filter(status=status_filter)
            if username:
                qs = qs.filter(user__username__icontains=username)
            paginator = Paginator(qs, 20)
            page_obj = paginator.get_page(request.GET.get("page"))
        except Exception:
            module_ready = False

    return render(
        request,
        "manage_panel/cards.html",
        {
            "active_tab": "cards",
            "module_ready": module_ready,
            "page_obj": page_obj,
            "status_filter": status_filter,
            "username": username,
            "status_choices": [
                ("PENDING", "Đang xử lý"),
                ("SUCCESS", "Thành công"),
                ("WRONG_AMOUNT", "Sai mệnh giá"),
                ("FAILED", "Thất bại"),
            ],
        },
    )


@staff_required
@require_POST
def card_recheck_view(request, pk: int):
    CardTopup = _get_card_topup_model()
    if CardTopup is None:
        messages.error(request, "Module nạp thẻ chưa sẵn sàng.")
        return redirect("manage_panel:cards")

    card = get_object_or_404(CardTopup, pk=pk)
    if card.status not in ("PENDING", "FAILED"):
        messages.warning(request, "Chỉ kiểm tra lại được thẻ đang PENDING hoặc FAILED.")
        return redirect("manage_panel:cards")

    try:
        from providers.card_provider import CardProviderError, TheSieuReCardProvider
        from topup.services import process_card_result
    except ImportError as exc:
        messages.error(request, f"Thiếu module xử lý thẻ: {exc}")
        return redirect("manage_panel:cards")

    code = _decrypt_card_code(card)
    provider = TheSieuReCardProvider()
    try:
        result = provider.check_status(
            request_id=str(card.request_id),
            telco=card.telco,
            code=code,
            serial=card.serial,
            amount=card.declared_amount,
        )
    except CardProviderError as exc:
        log_action(
            request,
            AuditLog.Action.RECHECK_CARD,
            target_user=card.user,
            detail=f"Card#{card.id} lỗi kiểm tra lại: {exc}",
        )
        messages.error(request, f"Lỗi kiểm tra thẻ #{card.id}: {exc}")
        return redirect("manage_panel:cards")

    updated = process_card_result(
        request_id=str(card.request_id),
        status=result.get("status", "PENDING"),
        real_amount=result.get("real_amount"),
        credited_amount=result.get("credited_amount"),
        provider_response=result.get("raw", result),
        message=result.get("message", ""),
        fee_percent=result.get("fee_percent"),
        fee_amount=result.get("fee_amount"),
    )
    log_action(
        request,
        AuditLog.Action.RECHECK_CARD,
        target_user=card.user,
        detail=f"Card#{card.id} ({card.request_id}) -> {updated.status if updated else result.get('status')}",
    )
    messages.success(
        request,
        f"Đã kiểm tra lại thẻ #{card.id}: trạng thái {updated.status if updated else result.get('status')}.",
    )
    return redirect("manage_panel:cards")


@staff_required
@require_POST
def card_manual_credit_view(request, pk: int):
    CardTopup = _get_card_topup_model()
    if CardTopup is None:
        messages.error(request, "Module nạp thẻ chưa sẵn sàng.")
        return redirect("manage_panel:cards")

    raw_amount = (request.POST.get("amount") or "").strip()

    with transaction.atomic():
        card = get_object_or_404(CardTopup.objects.select_for_update(), pk=pk)
        if card.status not in ("PENDING", "FAILED"):
            messages.warning(request, f"Thẻ #{card.id} đang ở trạng thái {card.status}, không thể cộng tay.")
            return redirect("manage_panel:cards")

        try:
            credit_amount = int(raw_amount) if raw_amount else int(card.declared_amount)
        except (TypeError, ValueError):
            messages.error(request, "Số tiền cộng tay không hợp lệ.")
            return redirect("manage_panel:cards")

        if credit_amount <= 0:
            messages.error(request, "Số tiền cộng tay phải lớn hơn 0.")
            return redirect("manage_panel:cards")

        tx = wallet_apply(
            card.user,
            amount=credit_amount,
            tx_type=Transaction.Type.TOPUP_CARD,
            ref_type="CardTopup",
            ref_id=str(card.id),
            note=f"Admin cộng tay thẻ {card.telco} ({card.masked_code})",
            created_by=request.user,
        )
        card.status = "SUCCESS"
        card.real_amount = credit_amount
        card.credited_amount = credit_amount
        card.provider_message = f"Admin {request.user.username} cộng tay"
        card.save(update_fields=["status", "real_amount", "credited_amount", "provider_message", "updated_at"])

    log_action(
        request,
        AuditLog.Action.MANUAL_CARD_CREDIT,
        target_user=card.user,
        detail=f"Card#{card.id} cộng tay {credit_amount}đ (số dư sau {tx.balance_after}đ)",
    )
    messages.success(request, f"Đã cộng tay {credit_amount:,}đ cho thẻ #{card.id} ({card.user.username}).")
    return redirect("manage_panel:cards")


@staff_required
def rentals_list_view(request):
    status_filter = (request.GET.get("status") or "").strip()
    username = (request.GET.get("username") or "").strip()

    PhoneRental = _get_phone_rental_model()
    page_obj = None
    module_ready = PhoneRental is not None

    if PhoneRental is not None:
        try:
            qs = PhoneRental.objects.select_related("user").order_by("-created_at", "-id")
            if status_filter:
                qs = qs.filter(status=status_filter)
            if username:
                qs = qs.filter(user__username__icontains=username)
            paginator = Paginator(qs, 20)
            page_obj = paginator.get_page(request.GET.get("page"))
        except Exception:
            module_ready = False

    return render(
        request,
        "manage_panel/rentals.html",
        {
            "active_tab": "rentals",
            "module_ready": module_ready,
            "page_obj": page_obj,
            "status_filter": status_filter,
            "username": username,
            "status_choices": [
                ("PENDING", "Đang chờ SMS"),
                ("RECEIVED", "Đã nhận SMS"),
                ("FINISHED", "Hoàn tất"),
                ("CANCELED", "Đã hủy"),
                ("TIMEOUT", "Hết hạn"),
                ("BANNED", "Bị khóa"),
            ],
        },
    )


@staff_required
@require_POST
def rental_cancel_view(request, pk: int):
    PhoneRental = _get_phone_rental_model()
    if PhoneRental is None:
        messages.error(request, "Module thuê số chưa sẵn sàng.")
        return redirect("manage_panel:rentals")

    rental = get_object_or_404(PhoneRental, pk=pk)
    if rental.status != "PENDING":
        messages.warning(request, f"Đơn thuê #{rental.id} không ở trạng thái PENDING.")
        return redirect("manage_panel:rentals")

    if rental.provider_order_id:
        try:
            from providers.fivesim import FiveSimClient

            FiveSimClient().cancel(rental.provider_order_id)
        except Exception:
            pass

    refunded = False
    try:
        from rental.services import refund_rental

        refund_rental(rental.id, new_status="CANCELED")
        refunded = True
    except ImportError:
        with transaction.atomic():
            locked = PhoneRental.objects.select_for_update().get(pk=rental.pk)
            if locked.status == "PENDING" and not locked.sms_code:
                locked.status = "CANCELED"
                locked.finished_at = timezone.now()
                locked.save(update_fields=["status", "finished_at"])
                wallet_apply(
                    locked.user,
                    amount=locked.price_charged,
                    tx_type=Transaction.Type.REFUND,
                    ref_type="PhoneRental",
                    ref_id=str(locked.id),
                    note=f"Admin {request.user.username} hủy & hoàn tiền đơn #{locked.id}",
                    created_by=request.user,
                )
                refunded = True

    if refunded:
        log_action(
            request,
            AuditLog.Action.CANCEL_RENTAL,
            target_user=rental.user,
            detail=f"Hủy & hoàn {rental.price_charged}đ cho PhoneRental#{rental.id}",
        )
        messages.success(request, f"Đã hủy đơn #{rental.id} và hoàn {rental.price_charged:,}đ.")
    else:
        messages.warning(request, f"Không thể hoàn tiền đơn #{rental.id} (có thể đã nhận SMS hoặc đã xử lý).")

    return redirect("manage_panel:rentals")


@staff_required
def settings_view(request):
    initial = {
        "rent_price_vnd": get_int_setting("rent_price_vnd", 30000),
        "fivesim_low_balance_alert": get_int_setting("fivesim_low_balance_alert", 100),
        "max_cost_rub": get_int_setting("max_cost_rub", 50),
        "rub_to_vnd_rate": get_int_setting("rub_to_vnd_rate", 350),
        "discord_contact": get_setting("discord_contact", "@thangtgm"),
        "maintenance_mode": get_bool_setting("maintenance_mode", False),
        "announcement": get_setting("announcement", ""),
    }

    if request.method == "POST":
        form = SiteSettingsForm(request.POST)
        if form.is_valid():
            cleaned = form.cleaned_data
            changes = []
            for key, new_val in cleaned.items():
                stored_val = "true" if (key == "maintenance_mode" and new_val) else (
                    "false" if key == "maintenance_mode" else str(new_val)
                )
                old_val = str(get_setting(key, ""))
                if old_val != stored_val:
                    changes.append(f"{key}: {old_val!r} -> {stored_val!r}")
                set_setting(key, stored_val)

            log_action(
                request,
                AuditLog.Action.UPDATE_SETTINGS,
                detail="; ".join(changes) if changes else "Lưu cấu hình (không thay đổi giá trị)",
            )
            messages.success(request, "Đã cập nhật cấu hình hệ thống.")
            return redirect("manage_panel:settings")
    else:
        form = SiteSettingsForm(initial=initial)

    return render(
        request,
        "manage_panel/settings.html",
        {
            "active_tab": "settings",
            "form": form,
        },
    )


@staff_required
def audit_logs_view(request):
    action_filter = (request.GET.get("action") or "").strip()
    username = (request.GET.get("username") or "").strip()

    qs = AuditLog.objects.select_related("admin", "target_user").order_by("-created_at", "-id")
    if action_filter:
        qs = qs.filter(action=action_filter)
    if username:
        qs = qs.filter(target_user__username__icontains=username)

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "manage_panel/audit_logs.html",
        {
            "active_tab": "audit_logs",
            "page_obj": page_obj,
            "action_filter": action_filter,
            "username": username,
            "action_choices": AuditLog.Action.choices,
        },
    )
