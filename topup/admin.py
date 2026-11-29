from django.contrib import admin

from .models import CardTopup


@admin.register(CardTopup)
class CardTopupAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "telco",
        "declared_amount",
        "real_amount",
        "credited_amount",
        "masked_code",
        "serial",
        "status",
        "created_at",
    )
    list_filter = ("status", "telco", "created_at")
    search_fields = ("user__username", "serial", "request_id", "masked_code")
    readonly_fields = (
        "user",
        "telco",
        "declared_amount",
        "serial",
        "masked_code",
        "request_id",
        "status",
        "real_amount",
        "credited_amount",
        "fee_percent",
        "fee_amount",
        "provider_message",
        "provider_response",
        "created_at",
        "updated_at",
    )
    exclude = ("encrypted_code",)
    ordering = ("-created_at",)
