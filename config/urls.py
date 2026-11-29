"""
URL configuration for WebsiteThueSDTNuocNgoai.

Other apps (`topup`, `rental`, `manage_panel`) are automatically included
when their `<app>.urls` module exists.
"""
import importlib.util

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path(settings.ADMIN_URL_PATH or "admin/", admin.site.urls),
    path("", include("core.urls")),
    path("", include("accounts.urls")),
    path("", include("wallet.urls")),
]

# Optional module URLs (wired automatically when present)
for _pkg in ("topup", "rental", "manage_panel"):
    if importlib.util.find_spec(_pkg) is not None and importlib.util.find_spec(f"{_pkg}.urls") is not None:
        urlpatterns.append(path("", include(f"{_pkg}.urls")))
