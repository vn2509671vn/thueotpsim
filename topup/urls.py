from django.urls import path

from . import views

app_name = "topup"

urlpatterns = [
    path("topup/", views.topup_index_view, name="index"),
    path("topup/card/", views.card_topup_view, name="card"),
    path("topup/bank/", views.bank_topup_view, name="bank"),
    path("topup/history/", views.topup_history_view, name="history"),
    path("api/card/callback/", views.card_callback_view, name="card_callback"),
]
