import logging
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core.models import get_bool_setting, get_int_setting, get_setting
from providers.fivesim import FiveSimClient, ProviderError
from wallet.models import Transaction
from wallet.services import InsufficientBalanceError, apply as wallet_apply

from .models import PhoneRental, get_country_display

User = get_user_model()
logger = logging.getLogger(__name__)

MAX_PENDING_RENTALS = 3
DEFAULT_EXPIRY_MINUTES = 20


class RentalError(Exception):
    """User-facing error during phone rental operations."""


def _fivesim_config() -> tuple[str, str, str]:
    country = (getattr(settings, "FIVESIM_COUNTRY", "usa") or "usa").strip()
    operator = (getattr(settings, "FIVESIM_OPERATOR", "any") or "any").strip()
    product = (getattr(settings, "FIVESIM_PRODUCT", "roblox") or "roblox").strip()
    return country, operator, product


def _parse_expires(raw_expires: str | None):
    if raw_expires:
        dt = parse_datetime(str(raw_expires))
        if dt is not None:
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt, timezone.utc)
            return dt
    return timezone.now() + timedelta(minutes=DEFAULT_EXPIRY_MINUTES)


def _extract_sms(data_or_sms_list) -> tuple[str, str]:
    if not data_or_sms_list:
        return "", ""
    sms_list: list = []
    root_code = ""
    root_text = ""
    if isinstance(data_or_sms_list, dict):
        sms_list = data_or_sms_list.get("sms") or []
        root_code = str(
            data_or_sms_list.get("code")
            or data_or_sms_list.get("sms_code")
            or ""
        ).strip()
        root_text = str(data_or_sms_list.get("text") or "").strip()
    elif isinstance(data_or_sms_list, list):
        sms_list = data_or_sms_list

    texts: list[str] = []
    if root_text:
        texts.append(root_text)
    code = root_code

    for item in sms_list:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if text:
            texts.append(text)
        item_code = str(item.get("code") or "").strip()
        if item_code:
            code = item_code

    joined_text = "\n".join(texts).strip()
    if not code and joined_text:
        match = re.search(r"\b(\d{4,8})\b", joined_text)
        if match:
            code = match.group(1)
    return code[:32], joined_text


def _get_max_cost_limit() -> Decimal:
    raw_max_cost = get_setting("max_cost_rub", "0")
    try:
        return Decimal(str(raw_max_cost or "0"))
    except InvalidOperation:
        return Decimal("0")


def get_roblox_countries() -> list[dict]:
    """
    Fetch and cache 5sim availability & rates across all countries for Roblox (30s).
    Returns a sorted list of country dicts with count > 0 (respecting max_cost_rub if > 0):
    [{slug, name, count, min_cost_rub, max_rate, best_operator, operators}, ...]
    """
    _, _, product = _fivesim_config()
    max_cost_limit = _get_max_cost_limit()
    cache_key = f"fivesim_roblox_countries:{product}:{max_cost_limit}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        raw = FiveSimClient().get_prices(country=None, product=product)
    except ProviderError as exc:
        logger.warning("5sim get_prices failed: %s", exc)
        return []

    if not isinstance(raw, dict):
        return []

    if product in raw and isinstance(raw[product], dict):
        countries_map = raw[product]
    else:
        countries_map = raw

    countries: list[dict] = []
    for country_slug, country_val in countries_map.items():
        if not isinstance(country_val, dict):
            continue

        if product in country_val and isinstance(country_val[product], dict):
            operators_map = country_val[product]
        else:
            operators_map = country_val

        operators: list[dict] = []
        for op_name, info in operators_map.items():
            if not isinstance(info, dict):
                continue
            try:
                cnt = int(info.get("count") or 0)
            except (TypeError, ValueError):
                cnt = 0
            if cnt <= 0:
                continue

            cost: Decimal | None = None
            raw_cost = info.get("cost")
            if raw_cost is not None:
                try:
                    cost = Decimal(str(raw_cost))
                except InvalidOperation:
                    cost = None

            if max_cost_limit > 0 and (cost is None or cost > max_cost_limit):
                continue

            rate = 0.0
            raw_rate = info.get("rate")
            if raw_rate is not None:
                try:
                    rate = float(raw_rate)
                except (TypeError, ValueError):
                    rate = 0.0

            operators.append(
                {
                    "operator": str(op_name),
                    "cost": cost,
                    "count": cnt,
                    "rate": rate,
                }
            )

        if not operators:
            continue

        operators.sort(
            key=lambda op: (
                -(op["rate"] or 0.0),
                op["cost"] if op["cost"] is not None else Decimal("999999"),
                -op["count"],
            )
        )
        total_count = sum(op["count"] for op in operators)
        costs = [op["cost"] for op in operators if op["cost"] is not None]
        min_cost = min(costs) if costs else None
        max_rate = max((op["rate"] or 0.0) for op in operators)

        countries.append(
            {
                "slug": str(country_slug),
                "name": get_country_display(str(country_slug)),
                "count": total_count,
                "min_cost_rub": min_cost,
                "max_rate": max_rate,
                "best_operator": operators[0]["operator"],
                "operators": operators,
            }
        )

    countries.sort(
        key=lambda c: (
            -(c["max_rate"] or 0.0),
            c["min_cost_rub"] if c["min_cost_rub"] is not None else Decimal("999999"),
            -c["count"],
        )
    )
    cache.set(cache_key, countries, timeout=30)
    return countries


def get_availability() -> dict:
    """
    Summarize 5sim availability & cost across all available countries for Roblox.
    Returns {count, min_cost_rub, max_cost_rub, available, error}.
    """
    countries = get_roblox_countries()
    total_count = sum(c["count"] for c in countries)
    costs = [c["min_cost_rub"] for c in countries if c["min_cost_rub"] is not None]
    return {
        "count": total_count,
        "min_cost_rub": min(costs) if costs else None,
        "max_cost_rub": max(costs) if costs else None,
        "available": total_count > 0,
        "error": "",
    }


NON_RETRYABLE_PROVIDER_ERRORS = (
    "not enough user balance",
    "unauthorized",
    "http 401",
    "http 403",
    "chưa cấu hình fivesim_api_key",
)


def _is_non_retryable_error(exc: ProviderError) -> bool:
    msg = str(exc).lower()
    return any(token in msg for token in NON_RETRYABLE_PROVIDER_ERRORS)


def rent_number(user, mode: str = "smart", country: str | None = None) -> PhoneRental:
    """
    Validate balance/limits, deduct balance atomically BEFORE calling 5sim,
    then buy number from 5sim (with Smart Buy fallback or Manual country selection,
    refunding automatically on failure).
    """
    if user.is_locked:
        raise RentalError("Tài khoản của bạn đang bị khóa, không thể thuê số.")

    if get_bool_setting("maintenance_mode", False):
        raise RentalError("Hệ thống đang bảo trì tạm thời. Vui lòng thử lại sau.")

    price = get_int_setting("rent_price_vnd", 30000)
    if price <= 0:
        raise RentalError("Cấu hình giá thuê số không hợp lệ.")

    pending_count = PhoneRental.objects.filter(
        user=user,
        status=PhoneRental.Status.PENDING,
    ).count()
    if pending_count >= MAX_PENDING_RENTALS:
        raise RentalError(
            f"Bạn chỉ được giữ tối đa {MAX_PENDING_RENTALS} số đang chờ SMS cùng lúc."
        )

    if user.balance < price:
        raise RentalError(
            f"Số dư không đủ (cần {price:,}đ, hiện có {user.balance:,}đ). Vui lòng nạp thêm thẻ."
        )

    normalized_mode = (mode or "smart").strip().lower()
    if normalized_mode not in ("smart", "manual"):
        raise RentalError("Chế độ thuê số không hợp lệ.")

    countries = get_roblox_countries()
    candidates: list[tuple[str, str]] = []

    if normalized_mode == "manual":
        chosen_slug = (country or "").strip().lower()
        if not chosen_slug:
            raise RentalError("Vui lòng chọn quốc gia muốn thuê số.")
        matched = next((c for c in countries if c["slug"].lower() == chosen_slug), None)
        if matched is None:
            raise RentalError(
                "Quốc gia bạn chọn hiện đã hết số hoặc vượt ngưỡng giá cho phép. Vui lòng chọn quốc gia khác."
            )
        candidates = [(matched["slug"], op["operator"]) for op in matched["operators"][:3]]
    else:
        if not countries:
            raise RentalError("Hiện tại đã hết số khả dụng trên hệ thống. Vui lòng thử lại sau ít phút.")
        all_ops: list[tuple[str, str, float, Decimal, int]] = []
        for c in countries:
            for op in c["operators"]:
                all_ops.append(
                    (
                        c["slug"],
                        op["operator"],
                        op["rate"] or 0.0,
                        op["cost"] if op["cost"] is not None else Decimal("999999"),
                        op["count"],
                    )
                )
        all_ops.sort(key=lambda item: (-item[2], item[3], -item[4]))
        candidates = [(item[0], item[1]) for item in all_ops[:5]]

    _, _, product = _fivesim_config()
    initial_country, initial_operator = candidates[0]

    # Step 2: Short atomic DB transaction to lock user, deduct balance, create PENDING rental
    with transaction.atomic():
        locked_user = User.objects.select_for_update().get(pk=user.pk)
        if locked_user.is_locked:
            raise RentalError("Tài khoản của bạn đang bị khóa.")

        current_pending = PhoneRental.objects.filter(
            user=locked_user,
            status=PhoneRental.Status.PENDING,
        ).count()
        if current_pending >= MAX_PENDING_RENTALS:
            raise RentalError(
                f"Bạn chỉ được giữ tối đa {MAX_PENDING_RENTALS} số đang chờ SMS cùng lúc."
            )

        rental = PhoneRental.objects.create(
            user=locked_user,
            service=product,
            country=initial_country,
            operator=initial_operator,
            phone="",
            price_charged=price,
            status=PhoneRental.Status.PENDING,
        )

        try:
            wallet_apply(
                locked_user,
                -price,
                Transaction.Type.RENT_PHONE,
                ref_type="PhoneRental",
                ref_id=str(rental.id),
                note=f"Thuê số {initial_country}/{product} (#{rental.id})",
            )
        except InsufficientBalanceError as exc:
            raise RentalError(str(exc)) from exc

        user.balance = locked_user.balance

    # Step 3: Call 5sim outside transaction (with candidate fallback)
    client = FiveSimClient()
    order_data = None
    last_exc: ProviderError | None = None
    chosen_country = initial_country
    chosen_operator = initial_operator

    for cand_country, cand_operator in candidates:
        try:
            order_data = client.buy(cand_country, cand_operator, product)
            chosen_country = cand_country
            chosen_operator = cand_operator
            break
        except ProviderError as exc:
            last_exc = exc
            logger.warning(
                "5sim buy attempt failed (%s/%s) for user %s: %s",
                cand_country,
                cand_operator,
                user.username,
                str(exc),
            )
            if _is_non_retryable_error(exc):
                break

    if order_data is None:
        logger.error("5sim buy failed for user %s: %s", user.username, str(last_exc))
        refund_rental(rental.id, PhoneRental.Status.FAILED)
        if getattr(user, "is_staff", False):
            msg = f"Không thể thuê số từ nhà cung cấp: {last_exc}. Số tiền đã được hoàn lại vào ví."
        else:
            msg = "Không thể thuê số từ nhà cung cấp lúc này. Số tiền đã được hoàn lại vào ví của bạn."
        raise RentalError(msg) from last_exc

    # Step 4: Save provider details
    raw_cost = order_data.get("price")
    cost_rub = None
    if raw_cost is not None:
        try:
            cost_rub = Decimal(str(raw_cost))
        except InvalidOperation:
            cost_rub = None

    actual_country = str(order_data.get("country") or chosen_country).strip().lower()
    actual_operator = str(order_data.get("operator") or chosen_operator).strip()

    rental.country = actual_country
    rental.operator = actual_operator
    rental.provider_order_id = order_data.get("id")
    rental.phone = str(order_data.get("phone") or "").strip()
    rental.cost_rub = cost_rub
    rental.expires_at = _parse_expires(order_data.get("expires"))
    rental.save(
        update_fields=[
            "country",
            "operator",
            "provider_order_id",
            "phone",
            "cost_rub",
            "expires_at",
        ]
    )

    return rental


def refund_rental(rental_id: int, new_status: str = PhoneRental.Status.CANCELED) -> bool:
    """
    Idempotently refund a rental without SMS and update its status.
    Returns True if refunded, False if already finalized or SMS received.
    """
    with transaction.atomic():
        rental = (
            PhoneRental.objects.select_for_update()
            .select_related("user")
            .get(pk=rental_id)
        )
        if rental.status not in (PhoneRental.Status.PENDING, PhoneRental.Status.RECEIVED) or rental.sms_code:
            return False

        rental.status = new_status
        rental.finished_at = timezone.now()
        rental.save(update_fields=["status", "finished_at"])

        wallet_apply(
            rental.user,
            rental.price_charged,
            Transaction.Type.REFUND,
            ref_type="PhoneRental",
            ref_id=str(rental.id),
            note=f"Hoàn tiền đơn thuê số #{rental.id} ({new_status})",
        )
        return True


def check_rental_status(rental_id: int, user=None) -> PhoneRental:
    """
    Check rental expiration & poll 5sim (cached 3s per order).
    Updates SMS code/status or refunds on timeout/cancel.
    """
    qs = PhoneRental.objects.all()
    if user is not None:
        qs = qs.filter(user=user)
    rental = qs.get(pk=rental_id)

    now = timezone.now()
    is_waiting_sms = (
        rental.status == PhoneRental.Status.PENDING
        or (rental.status == PhoneRental.Status.RECEIVED and not rental.sms_code)
    )
    if (
        is_waiting_sms
        and rental.expires_at is not None
        and rental.expires_at <= now
    ):
        if rental.provider_order_id:
            try:
                FiveSimClient().cancel(rental.provider_order_id)
            except ProviderError:
                pass
        refund_rental(rental.id, PhoneRental.Status.TIMEOUT)
        rental.refresh_from_db()
        return rental

    should_check_provider = is_waiting_sms and bool(rental.provider_order_id)

    if should_check_provider:
        cache_key = f"rental_check_{rental.id}"
        data = cache.get(cache_key)
        if data is None:
            try:
                data = FiveSimClient().check(rental.provider_order_id)
                if isinstance(data, dict):
                    cache.set(cache_key, data, timeout=3)
            except ProviderError:
                return rental

        code, text = _extract_sms(data)
        remote_status = str(data.get("status") or "").upper()

        if code:
            rental.sms_code = code
            rental.sms_text = text
            rental.status = PhoneRental.Status.RECEIVED
            if not rental.finished_at:
                rental.finished_at = now
            rental.save(update_fields=["sms_code", "sms_text", "status", "finished_at"])
            if rental.provider_order_id:
                try:
                    FiveSimClient().finish(rental.provider_order_id)
                except ProviderError:
                    pass
        elif remote_status == "RECEIVED":
            # Remote says received but sms code hasn't populated yet.
            # Do NOT mark status RECEIVED with empty code unless code is found;
            # store text if available and keep checking.
            if text and text != rental.sms_text:
                rental.sms_text = text
                rental.save(update_fields=["sms_text"])
        elif remote_status in {
            PhoneRental.Status.CANCELED,
            PhoneRental.Status.TIMEOUT,
            PhoneRental.Status.BANNED,
        } and not rental.sms_code:
            refund_rental(rental.id, remote_status)
            rental.refresh_from_db()
        elif remote_status == PhoneRental.Status.FINISHED and rental.sms_code:
            rental.status = PhoneRental.Status.FINISHED
            rental.finished_at = now
            rental.save(update_fields=["status", "finished_at"])

    return rental


def finish_rental(rental_id: int, user) -> PhoneRental:
    """Mark a received rental as finished (enforces ownership)."""
    rental = PhoneRental.objects.get(pk=rental_id, user=user)
    if rental.status == PhoneRental.Status.FINISHED:
        return rental
    if rental.status not in {PhoneRental.Status.PENDING, PhoneRental.Status.RECEIVED}:
        raise RentalError("Đơn thuê số này đã kết thúc.")
    if rental.status == PhoneRental.Status.PENDING and not rental.sms_code:
        raise RentalError("Chưa nhận được mã OTP. Vui lòng bấm Hủy để được hoàn tiền.")

    if rental.provider_order_id:
        try:
            FiveSimClient().finish(rental.provider_order_id)
        except ProviderError:
            pass

    rental.status = PhoneRental.Status.FINISHED
    rental.finished_at = timezone.now()
    rental.save(update_fields=["status", "finished_at"])
    return rental


def cancel_rental(rental_id: int, user) -> PhoneRental:
    """Cancel a PENDING rental with no SMS and refund user (enforces ownership)."""
    rental = PhoneRental.objects.get(pk=rental_id, user=user)
    if rental.status != PhoneRental.Status.PENDING or rental.sms_code:
        raise RentalError("Không thể hủy đơn đã nhận SMS hoặc đã kết thúc.")

    if rental.provider_order_id:
        try:
            FiveSimClient().cancel(rental.provider_order_id)
        except ProviderError:
            pass

    refunded = refund_rental(rental.id, PhoneRental.Status.CANCELED)
    if not refunded:
        raise RentalError("Đơn thuê số đã được xử lý trước đó.")
    rental.refresh_from_db()
    return rental


def sync_pending_rentals() -> dict[str, int]:
    """Expire and refund all rentals past expires_at without SMS (called by /internal/tick/)."""
    now = timezone.now()
    expired = PhoneRental.objects.filter(
        status__in=[PhoneRental.Status.PENDING, PhoneRental.Status.RECEIVED],
        sms_code="",
        expires_at__isnull=False,
        expires_at__lte=now,
    )
    refunded_count = 0
    client = FiveSimClient()
    for rental in expired:
        if rental.provider_order_id:
            try:
                client.cancel(rental.provider_order_id)
            except ProviderError:
                pass
        if refund_rental(rental.id, PhoneRental.Status.TIMEOUT):
            refunded_count += 1
    return {"expired_refunded": refunded_count}
