from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "admin", "action", "target_user", "ip")
    list_filter = ("action", "created_at")
    search_fields = ("admin__username", "target_user__username", "detail", "ip")
    readonly_fields = ("admin", "action", "target_user", "detail", "ip", "created_at")
