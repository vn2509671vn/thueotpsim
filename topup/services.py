from datetime import timedelta
from decimal import Decimal
import logging
import uuid
from typing import Any

from django.db import transaction
from django.utils import timezone

from providers.card_provider import CardProvider, CardProviderError, TheSieuReCardProvider
from wallet import services as wallet_services

from .models import CardTopup

logger = logging.getLogger(__name__)


def get_card_provider() -> CardProvider:
    return TheSieuReCardProvider()


def _parse_uuid(value: Any) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value).strip())
    except (ValueError, TypeError, AttributeError):
        return None


def process_card_result(
    request_id: str | uuid.UUID,
    status: str,
    real_amount: int | None,
    credited_amount: int | None,
    provider_response: dict[str, Any] | None,
    message: str = "",
    fee_percent: Decimal | None = None,
    fee_amount: int | None = None,
) -> CardTopup | None:
    """
    Atomically and idempotently apply a card charging outcome.
    If the CardTopup is no longer PENDING, returns immediately without side effects.
    """
    parsed_uuid = _parse_uuid(request_id)
    if parsed_uuid is None:
        return None

    with transaction.atomic():
        topup = (
            CardTopup.objects.select_for_update()
            .select_related("user")
            .filter(request_id=parsed_uuid)
            .first()
        )
        if topup is None:
            return None

        if topup.status != CardTopup.Status.PENDING:
            return topup

        if status not in CardTopup.Status.values:
            status = CardTopup.Status.FAILED

        topup.status = status
        topup.real_amount = real_amount
        topup.credited_amount = credited_amount
        topup.fee_percent = fee_percent
        topup.fee_amount = fee_amount
        topup.provider_message = message or ""
        topup.provider_response = provider_response or {}
        topup.save(
            update_fields=[
                "status",
                "real_amount",
                "credited_amount",
                "fee_percent",
                "fee_amount",
                "provider_message",
                "provider_response",
                "updated_at",
            ]
        )

        credit_val = int(credited_amount) if credited_amount is not None else 0
        if credit_val > 0 and status in (
            CardTopup.Status.SUCCESS,
            CardTopup.Status.WRONG_AMOUNT,
        ):
            wallet_services.apply(
                topup.user,
                credit_val,
                "TOPUP_CARD",
                ref_type="CardTopup",
                ref_id=str(topup.id),
                note=f"Nạp thẻ {topup.get_telco_display()} {topup.masked_code} (thực nhận {credit_val:,}đ)",
            )

        return topup


def sync_pending_cards(provider: CardProvider | None = None) -> dict[str, int]:
    """
    Poll pending cards older than 1 minute; expire cards older than 30 minutes as FAILED.
    Called periodically by core /internal/tick/.
    """
    now = timezone.now()
    one_minute_ago = now - timedelta(minutes=1)
    thirty_minutes_ago = now - timedelta(minutes=30)

    pending_cards = list(
        CardTopup.objects.filter(
            status=CardTopup.Status.PENDING,
            created_at__lt=one_minute_ago,
        ).order_by("created_at")[:50]
    )

    stats = {
        "checked": 0,
        "updated": 0,
        "timed_out": 0,
        "errors": 0,
    }

    if not pending_cards:
        return stats

    client = provider or get_card_provider()

    for card in pending_cards:
        stats["checked"] += 1
        if card.created_at < thirty_minutes_ago:
            process_card_result(
                request_id=card.request_id,
                status=CardTopup.Status.FAILED,
                real_amount=0,
                credited_amount=0,
                provider_response={"timeout": True},
                message="Quá thời gian xử lý (30 phút).",
            )
            stats["timed_out"] += 1
            continue

        try:
            raw_code = card.get_decrypted_code()
            result = client.check_status(
                request_id=str(card.request_id),
                telco=card.telco,
                code=raw_code,
                serial=card.serial,
                amount=card.declared_amount,
            )
        except CardProviderError as exc:
            logger.warning("sync_pending_cards provider error for request_id=%s: %s", card.request_id, exc)
            stats["errors"] += 1
            continue
        except Exception as exc:
            logger.exception("sync_pending_cards unexpected error for request_id=%s: %s", card.request_id, exc)
            stats["errors"] += 1
            continue

        if result.get("status") != CardTopup.Status.PENDING:
            process_card_result(
                request_id=card.request_id,
                status=result["status"],
                real_amount=result.get("real_amount"),
                credited_amount=result.get("credited_amount"),
                provider_response=result.get("raw") or {},
                message=result.get("message") or "",
                fee_percent=result.get("fee_percent"),
                fee_amount=result.get("fee_amount"),
            )
            stats["updated"] += 1

    return stats
