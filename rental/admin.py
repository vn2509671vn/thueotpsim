from django.contrib import admin

from .models import PhoneRental


@admin.register(PhoneRental)
class PhoneRentalAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "phone",
        "provider_order_id",
        "status",
        "sms_code",
        "price_charged",
        "cost_rub",
        "created_at",
    )
    list_filter = ("status", "service", "country", "created_at")
    search_fields = ("user__username", "phone", "provider_order_id", "sms_code")
    readonly_fields = ("created_at",)
