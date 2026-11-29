import hmac
import threading

from django.conf import settings
from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods

from .models import get_bool_setting, get_int_setting, get_setting

_TICK_THREAD_LOCK = threading.Lock()
_PG_ADVISORY_LOCK_ID = 918273645


@require_GET
def home_view(request):
    rent_price_vnd = get_int_setting("rent_price_vnd", 30000)
    announcement = get_setting("announcement", "")
    maintenance_mode = get_bool_setting("maintenance_mode", False)
    discord_contact = get_setting("discord_contact", "@thangtgm")
    return render(
        request,
        "core/home.html",
        {
            "rent_price_vnd": rent_price_vnd,
            "announcement": announcement,
            "maintenance_mode": maintenance_mode,
            "discord_contact": discord_contact,
        },
    )


@require_GET
def healthz_view(request):
    return HttpResponse("OK", status=200, content_type="text/plain")


def _run_sync_tasks() -> dict:
    results = {}

    try:
        from topup.services import sync_pending_cards

        results["cards"] = sync_pending_cards()
    except ImportError:
        results["cards"] = "not_installed"
    except Exception as exc:
        results["cards_error"] = str(exc)

    try:
        from rental.services import sync_pending_rentals

        results["rentals"] = sync_pending_rentals()
    except ImportError:
        results["rentals"] = "not_installed"
    except Exception as exc:
        results["rentals_error"] = str(exc)

    return results


@csrf_exempt
@require_http_methods(["GET", "POST"])
def internal_tick_view(request):
    expected_token = getattr(settings, "TICK_TOKEN", "") or ""
    provided_token = (
        request.headers.get("X-Tick-Token")
        or request.GET.get("token")
        or request.POST.get("token")
        or ""
    )

    if not expected_token or not hmac.compare_digest(provided_token, expected_token):
        return JsonResponse({"ok": False, "error": "forbidden"}, status=403)

    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s)", [_PG_ADVISORY_LOCK_ID])
            acquired = bool(cursor.fetchone()[0])
            if not acquired:
                return JsonResponse({"ok": True, "skipped": "locked"})
            try:
                results = _run_sync_tasks()
            finally:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [_PG_ADVISORY_LOCK_ID])
        return JsonResponse({"ok": True, "results": results})

    if not _TICK_THREAD_LOCK.acquire(blocking=False):
        return JsonResponse({"ok": True, "skipped": "locked"})
    try:
        results = _run_sync_tasks()
    finally:
        _TICK_THREAD_LOCK.release()

    return JsonResponse({"ok": True, "results": results})
