from django.conf import settings
from django.db import models


class PhoneRental(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Đang chờ SMS"
        RECEIVED = "RECEIVED", "Đã nhận SMS"
        CANCELED = "CANCELED", "Đã hủy"
        TIMEOUT = "TIMEOUT", "Hết hạn"
        BANNED = "BANNED", "Bị khóa số"
        FINISHED = "FINISHED", "Hoàn tất"
        FAILED = "FAILED", "Thất bại"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="rentals",
        verbose_name="Người dùng",
        db_index=True,
    )
    provider_order_id = models.BigIntegerField(
        "Mã đơn 5sim",
        null=True,
        blank=True,
        db_index=True,
    )
    service = models.CharField("Dịch vụ", max_length=50, default="roblox")
    country = models.CharField("Quốc gia", max_length=50, default="usa")
    operator = models.CharField("Nhà mạng", max_length=50, default="any")
    phone = models.CharField("Số điện thoại", max_length=32, blank=True, default="")
    price_charged = models.BigIntegerField("Giá thuê (VNĐ)")
    cost_rub = models.DecimalField(
        "Chi phí gốc (RUB)",
        max_digits=10,
        decimal_places=4,
        null=True,
        blank=True,
    )
    status = models.CharField(
        "Trạng thái",
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    sms_code = models.CharField("Mã OTP", max_length=32, blank=True, default="")
    sms_text = models.TextField("Nội dung SMS", blank=True, default="")
    expires_at = models.DateTimeField("Hết hạn lúc", null=True, blank=True)
    created_at = models.DateTimeField("Tạo lúc", auto_now_add=True, db_index=True)
    finished_at = models.DateTimeField("Kết thúc lúc", null=True, blank=True)

    class Meta:
        verbose_name = "Đơn thuê số"
        verbose_name_plural = "Danh sách thuê số"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["user", "status"], name="rental_user_status_idx"),
            models.Index(fields=["status", "expires_at"], name="rental_status_expires_idx"),
        ]

    @property
    def display_phone(self) -> str:
        """
        Strip country code (+1 / 1) for US numbers for cleaner UX with Roblox.
        e.g. +12193421435 -> 2193421435
        """
        if not self.phone:
            return ""
        raw = str(self.phone).strip()
        is_us = (self.country or "").lower() in ("usa", "us")
        if raw.startswith("+1"):
            return raw[2:].strip()
        if is_us and raw.startswith("1") and len(raw) == 11:
            return raw[1:]
        if raw.startswith("1") and len(raw) == 11:
            return raw[1:]
        return raw

    def __str__(self) -> str:
        phone_display = self.display_phone or self.phone or "chưa có số"
        return f"#{self.pk} {self.user.username} - {phone_display} ({self.status})"
