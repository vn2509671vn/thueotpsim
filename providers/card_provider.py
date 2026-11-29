from abc import ABC, abstractmethod
from decimal import Decimal, InvalidOperation
import hashlib
import hmac
import logging
from typing import Any

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)


class CardProviderError(Exception):
    """Raised when communicating with or parsing responses from the card provider fails."""


def _safe_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _safe_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _sanitize_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of payload with sensitive fields redacted before storing/logging."""
    sanitized = dict(payload)
    for secret_key in ("code", "partner_key", "sign", "callback_sign"):
        if secret_key in sanitized and sanitized[secret_key]:
            sanitized[secret_key] = "***REDACTED***"
    return sanitized


class CardProvider(ABC):
    """Abstract base class for Vietnamese telco card charging providers."""

    @abstractmethod
    def submit_card(
        self,
        telco: str,
        code: str,
        serial: str,
        amount: int,
        request_id: str,
    ) -> dict[str, Any]:
        """Submit a card for charging and return normalized status dict."""

    @abstractmethod
    def check_status(
        self,
        request_id: str,
        telco: str,
        code: str,
        serial: str,
        amount: int,
    ) -> dict[str, Any]:
        """Query current status of a previously submitted card."""

    @abstractmethod
    def verify_callback(self, payload: dict[str, Any]) -> bool:
        """Verify provider callback signature."""


class TheSieuReCardProvider(CardProvider):
    """Card charging client for chargingws/v2 (TheSieuRe-compatible API)."""

    STATUS_MAP = {
        1: "SUCCESS",
        2: "WRONG_AMOUNT",
        3: "FAILED",
        4: "FAILED",
        99: "PENDING",
    }

    def __init__(
        self,
        api_base: str | None = None,
        partner_id: str | None = None,
        partner_key: str | None = None,
        timeout: httpx.Timeout | None = None,
    ) -> None:
        self.api_base = (api_base if api_base is not None else getattr(settings, "CARD_API_BASE", "")).rstrip("/")
        self.partner_id = partner_id if partner_id is not None else getattr(settings, "CARD_PARTNER_ID", "")
        self.partner_key = partner_key if partner_key is not None else getattr(settings, "CARD_PARTNER_KEY", "")
        self.timeout = timeout or httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0)

    def _ensure_configured(self) -> None:
        if not self.api_base or not self.partner_id or not self.partner_key:
            raise CardProviderError("Cấu hình cổng nạp thẻ (CARD_API_BASE / CARD_PARTNER_ID / CARD_PARTNER_KEY) chưa đầy đủ.")

    def _compute_sign(self, code: str, serial: str) -> str:
        raw = f"{self.partner_key}{code}{serial}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest()

    @classmethod
    def map_status(cls, raw_status: Any) -> str:
        try:
            code_int = int(raw_status)
        except (TypeError, ValueError) as exc:
            raise CardProviderError(f"Trạng thái phản hồi không hợp lệ: {raw_status!r}") from exc
        if code_int in cls.STATUS_MAP:
            return cls.STATUS_MAP[code_int]
        # Treat any other non-pending error code as FAILED
        return "FAILED"

    @classmethod
    def parse_response(cls, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict) or "status" not in data:
            raise CardProviderError("Phản hồi từ cổng nạp thẻ không đúng định dạng.")

        status = cls.map_status(data.get("status"))
        real_amount = _safe_int(data.get("value"))
        credited_amount = _safe_int(data.get("amount"))
        fee_percent = _safe_decimal(data.get("fee_percent") or data.get("fees"))
        fee_amount = _safe_int(data.get("fee_amount"))
        message = str(data.get("message") or "")

        return {
            "status": status,
            "real_amount": real_amount,
            "credited_amount": credited_amount,
            "fee_percent": fee_percent,
            "fee_amount": fee_amount,
            "message": message,
            "raw": _sanitize_payload(data),
        }

    def _post_v2(self, payload: dict[str, Any], request_id: str) -> dict[str, Any]:
        self._ensure_configured()
        url = f"{self.api_base}/chargingws/v2"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
        except httpx.TimeoutException as exc:
            logger.warning("Card provider timeout for request_id=%s", request_id)
            raise CardProviderError("Kết nối cổng nạp thẻ bị quá thời gian.") from exc
        except httpx.HTTPError as exc:
            logger.warning("Card provider HTTP error for request_id=%s: %s", request_id, exc)
            raise CardProviderError("Không thể kết nối tới cổng nạp thẻ.") from exc
        except ValueError as exc:
            logger.warning("Card provider invalid JSON for request_id=%s", request_id)
            raise CardProviderError("Cổng nạp thẻ trả về dữ liệu không hợp lệ.") from exc

        return self.parse_response(data)

    def submit_card(
        self,
        telco: str,
        code: str,
        serial: str,
        amount: int,
        request_id: str,
    ) -> dict[str, Any]:
        payload = {
            "telco": telco,
            "code": code,
            "serial": serial,
            "amount": int(amount),
            "request_id": str(request_id),
            "partner_id": self.partner_id,
            "command": "charging",
            "sign": self._compute_sign(code, serial),
        }
        return self._post_v2(payload, str(request_id))

    def check_status(
        self,
        request_id: str,
        telco: str,
        code: str,
        serial: str,
        amount: int,
    ) -> dict[str, Any]:
        payload = {
            "telco": telco,
            "code": code,
            "serial": serial,
            "amount": int(amount),
            "request_id": str(request_id),
            "partner_id": self.partner_id,
            "command": "check",
            "sign": self._compute_sign(code, serial),
        }
        return self._post_v2(payload, str(request_id))

    def verify_callback(self, payload: dict[str, Any]) -> bool:
        if not self.partner_key or not isinstance(payload, dict):
            return False
        code = str(payload.get("code") or "")
        serial = str(payload.get("serial") or "")
        callback_sign = str(payload.get("callback_sign") or "").strip().lower()
        if not code or not serial or not callback_sign:
            return False
        expected_sign = self._compute_sign(code, serial).lower()
        return hmac.compare_digest(callback_sign, expected_sign)
