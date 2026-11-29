from django.conf import settings
from django.db import models


def get_client_ip(request) -> str | None:
    """Extract client IP address safely from X-Forwarded-For or REMOTE_ADDR."""
    if request is None:
        return None
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if xff:
        ip = xff.split(",")[0].strip()
        if ip:
            return ip
    remote = (request.META.get("REMOTE_ADDR") or "").strip()
    return remote or None


class AuditLog(models.Model):
    class Action(models.TextChoices):
        LOCK_USER = "LOCK_USER", "Khóa tài khoản"
        UNLOCK_USER = "UNLOCK_USER", "Mở khóa tài khoản"
        ADJUST_BALANCE = "ADJUST_BALANCE", "Điều chỉnh số dư"
        RESET_PASSWORD = "RESET_PASSWORD", "Đặt lại mật khẩu"
        MANUAL_CARD_CREDIT = "MANUAL_CARD_CREDIT", "Cộng tay thẻ cào"
        RECHECK_CARD = "RECHECK_CARD", "Kiểm tra lại thẻ cào"
        CANCEL_RENTAL = "CANCEL_RENTAL", "Hủy & hoàn tiền thuê số"
        UPDATE_SETTINGS = "UPDATE_SETTINGS", "Cập nhật cấu hình"

    admin = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="audit_actions",
        verbose_name="Quản trị viên",
    )
    action = models.CharField(
        "Hành động",
        max_length=50,
        choices=Action.choices,
        db_index=True,
    )
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_targets",
        verbose_name="Người dùng mục tiêu",
    )
    detail = models.TextField("Chi tiết", blank=True, default="")
    ip = models.GenericIPAddressField("Địa chỉ IP", null=True, blank=True)
    created_at = models.DateTimeField("Thời gian", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Nhật ký quản trị"
        verbose_name_plural = "Nhật ký quản trị"
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        admin_name = self.admin.username if self.admin else "system"
        target_name = self.target_user.username if self.target_user else "-"
        return f"[{self.action}] {admin_name} -> {target_name}"


def log_action(request, action: str, target_user=None, detail: str = "") -> AuditLog:
    """Record an administrative action in AuditLog."""
    admin_user = (
        request.user
        if request is not None and getattr(request, "user", None) and request.user.is_authenticated
        else None
    )
    return AuditLog.objects.create(
        admin=admin_user,
        action=action,
        target_user=target_user,
        detail=detail,
        ip=get_client_ip(request),
    )
