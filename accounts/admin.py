from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = (
        "username",
        "email",
        "balance",
        "is_locked",
        "must_change_password",
        "is_staff",
        "created_at",
    )
    list_filter = ("is_locked", "must_change_password", "is_staff", "is_superuser", "is_active")
    search_fields = ("username", "email", "last_login_ip")
    readonly_fields = ("balance", "created_at", "last_login_ip", "last_login", "date_joined")

    fieldsets = BaseUserAdmin.fieldsets + (
        (
            "Ví & Bảo mật",
            {
                "fields": (
                    "balance",
                    "is_locked",
                    "locked_reason",
                    "must_change_password",
                    "last_login_ip",
                    "created_at",
                )
            },
        ),
    )
