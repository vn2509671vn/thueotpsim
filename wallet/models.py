from django.conf import settings
from django.db import models


class Transaction(models.Model):
    class Type(models.TextChoices):
        TOPUP_CARD = "TOPUP_CARD", "Nạp thẻ cào"
        TOPUP_MANUAL = "TOPUP_MANUAL", "Nạp thủ công"
        RENT_PHONE = "RENT_PHONE", "Thuê số điện thoại"
        REFUND = "REFUND", "Hoàn tiền"
        ADMIN_ADJUST = "ADMIN_ADJUST", "Admin điều chỉnh"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="transactions",
        verbose_name="Người dùng",
    )
    type = models.CharField(
        "Loại giao dịch",
        max_length=20,
        choices=Type.choices,
    )
    amount = models.BigIntegerField("Số tiền (VNĐ)")
    balance_after = models.BigIntegerField("Số dư sau giao dịch (VNĐ)")
    ref_type = models.CharField("Loại tham chiếu", max_length=50, blank=True, default="")
    ref_id = models.CharField("Mã tham chiếu", max_length=100, blank=True, default="")
    note = models.TextField("Ghi chú", blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_transactions",
        verbose_name="Người tạo",
    )
    created_at = models.DateTimeField("Thời gian", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Giao dịch"
        verbose_name_plural = "Lịch sử giao dịch"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["user", "-created_at"], name="wallet_tx_user_created_idx"),
            models.Index(fields=["ref_type", "ref_id"], name="wallet_tx_ref_idx"),
        ]

    def __str__(self) -> str:
        sign = "+" if self.amount >= 0 else ""
        return f"{self.user.username} {self.type} {sign}{self.amount}đ -> {self.balance_after}đ"
