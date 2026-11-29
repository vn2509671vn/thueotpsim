from django.urls import path

from . import views

app_name = "rental"

urlpatterns = [
    path("rent/", views.rent_view, name="rent"),
    path("rent/history/", views.history_view, name="history"),
    path("rent/<int:pk>/", views.detail_view, name="detail"),
    path("rent/<int:pk>/finish/", views.finish_view, name="finish"),
    path("rent/<int:pk>/cancel/", views.cancel_view, name="cancel"),
    path("api/rental/<int:pk>/status/", views.api_rental_status_view, name="api_status"),
]
