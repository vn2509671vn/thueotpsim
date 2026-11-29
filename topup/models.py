import base64
import hashlib
import uuid

from cryptography.fernet import Fernet
from django.conf import settings
from django.db import models


def _get_fernet() -> Fernet:
    """Return a Fernet instance using settings.FERNET_KEY or a deterministic dev fallback from SECRET_KEY."""
    configured = (getattr(settings, "FERNET_KEY", "") or "").strip()
    if configured:
        key_bytes = configured.encode("utf-8")
    else:
        digest = hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()
        key_bytes = base64.urlsafe_b64encode(digest)
    return Fernet(key_bytes)


def encrypt_card_code(raw_code: str) -> str:
    return _get_fernet().encrypt(raw_code.encode("utf-8")).decode("utf-8")


def decrypt_card_code(encrypted_code: str) -> str:
    return _get_fernet().decrypt(encrypted_code.encode("utf-8")).decode("utf-8")


def mask_card_code(raw_code: str) -> str:
    cleaned = raw_code.strip()
    if len(cleaned) <= 4:
        return "*" * len(cleaned)
    return f"****{cleaned[-4:]}"


class CardTopup(models.Model):
    class Telco(models.TextChoices):
        VIETTEL = "VIETTEL", "Viettel"
        VINAPHONE = "VINAPHONE", "Vinaphone"
        MOBIFONE = "MOBIFONE", "Mobifone"
        VIETNAMOBILE = "VIETNAMOBILE", "Vietnamobile"
        ZING = "ZING", "Zing"
        GARENA = "GARENA", "Garena"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Đang xử lý"
        SUCCESS = "SUCCESS", "Thành công"
        WRONG_AMOUNT = "WRONG_AMOUNT", "Sai mệnh giá"
        FAILED = "FAILED", "Thất bại"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="card_topups",
        verbose_name="Người dùng",
    )
    telco = models.CharField("Nhà mạng", max_length=20, choices=Telco.choices)
    declared_amount = models.BigIntegerField("Mệnh giá khai báo (VNĐ)")
    serial = models.CharField("Số seri", max_length=64)
    encrypted_code = models.TextField("Mã thẻ (đã mã hóa)")
    masked_code = models.CharField("Mã thẻ (ẩn)", max_length=64)
    request_id = models.UUIDField(
        "Mã yêu cầu",
        default=uuid.uuid4,
        unique=True,
        db_index=True,
        editable=False,
    )
    status = models.CharField(
        "Trạng thái",
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    real_amount = models.BigIntegerField("Mệnh giá thực (VNĐ)", null=True, blank=True)
    credited_amount = models.BigIntegerField("Thực nhận (VNĐ)", null=True, blank=True)
    fee_percent = models.DecimalField(
        "Phí (%)",
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
    )
    fee_amount = models.BigIntegerField("Tiền phí (VNĐ)", null=True, blank=True)
    provider_message = models.TextField("Thông báo từ cổng", blank=True, default="")
    provider_response = models.JSONField("Phản hồi cổng", default=dict, blank=True)
    created_at = models.DateTimeField("Tạo lúc", auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField("Cập nhật lúc", auto_now=True)

    class Meta:
        verbose_name = "Nạp thẻ cào"
        verbose_name_plural = "Danh sách nạp thẻ cào"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["user", "-created_at"], name="topup_card_user_created_idx"),
            models.Index(fields=["status", "created_at"], name="topup_card_status_created_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} - {self.telco} {self.declared_amount}đ ({self.status})"

    @property
    def raw_code(self) -> str:
        """Return the full unmasked/decrypted card code, falling back to masked_code."""
        if not self.encrypted_code:
            return self.masked_code or ""
        try:
            return decrypt_card_code(self.encrypted_code)
        except Exception:
            return self.masked_code or ""

    def get_decrypted_code(self) -> str:
        return self.raw_code
