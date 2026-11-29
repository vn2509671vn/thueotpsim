from django.contrib import admin

from .models import Transaction


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "type", "amount", "balance_after", "ref_type", "ref_id", "created_at")
    list_filter = ("type", "created_at")
    search_fields = ("user__username", "ref_type", "ref_id", "note")
    readonly_fields = (
        "user",
        "type",
        "amount",
        "balance_after",
        "ref_type",
        "ref_id",
        "note",
        "created_by",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
