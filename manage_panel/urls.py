from django.urls import path

from . import views

app_name = "manage_panel"

urlpatterns = [
    path("manage/", views.dashboard_view, name="dashboard"),
    path("manage/users/", views.users_list_view, name="users"),
    path("manage/users/<int:pk>/", views.user_detail_view, name="user_detail"),
    path("manage/users/<int:pk>/lock/", views.user_lock_toggle_view, name="user_lock_toggle"),
    path("manage/users/<int:pk>/adjust-balance/", views.user_adjust_balance_view, name="user_adjust_balance"),
    path("manage/users/<int:pk>/reset-password/", views.user_reset_password_view, name="user_reset_password"),
    path("manage/transactions/", views.transactions_list_view, name="transactions"),
    path("manage/cards/", views.cards_list_view, name="cards"),
    path("manage/cards/<int:pk>/recheck/", views.card_recheck_view, name="card_recheck"),
    path("manage/cards/<int:pk>/credit/", views.card_manual_credit_view, name="card_manual_credit"),
    path("manage/rentals/", views.rentals_list_view, name="rentals"),
    path("manage/rentals/<int:pk>/cancel/", views.rental_cancel_view, name="rental_cancel"),
    path("manage/settings/", views.settings_view, name="settings"),
    path("manage/audit-logs/", views.audit_logs_view, name="audit_logs"),
]
