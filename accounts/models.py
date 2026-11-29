from django.contrib.auth.models import AbstractUser
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

username_validator = RegexValidator(
    regex=r"^[a-z0-9_]{4,20}$",
    message="Tên đăng nhập phải từ 4-20 ký tự, chỉ gồm chữ thường (a-z), số (0-9) và dấu gạch dưới (_).",
)


class User(AbstractUser):
    username = models.CharField(
        "Tên đăng nhập",
        max_length=20,
        unique=True,
        validators=[username_validator],
        help_text="4-20 ký tự: chữ thường a-z, số 0-9 và dấu _",
        error_messages={
            "unique": "Tên đăng nhập này đã được sử dụng.",
        },
    )
    email = models.EmailField("Email (tuỳ chọn)", blank=True, default="")
    balance = models.BigIntegerField("Số dư (VNĐ)", default=0)
    is_locked = models.BooleanField("Bị khóa", default=False)
    locked_reason = models.TextField("Lý do khóa", blank=True, default="")
    must_change_password = models.BooleanField("Bắt buộc đổi mật khẩu", default=False)
    created_at = models.DateTimeField("Ngày tạo", auto_now_add=True)
    last_login_ip = models.GenericIPAddressField("IP đăng nhập gần nhất", null=True, blank=True)

    class Meta:
        verbose_name = "Người dùng"
        verbose_name_plural = "Người dùng"
        constraints = [
            models.CheckConstraint(
                condition=Q(balance__gte=0),
                name="accounts_user_balance_gte_0",
            ),
        ]

    def __str__(self) -> str:
        return self.username
