from .models import get_bool_setting, get_int_setting, get_setting


def site_settings(request):
    return {
        "site_discord_contact": get_setting("discord_contact", "@thangtgm"),
        "site_rent_price_vnd": get_int_setting("rent_price_vnd", 30000),
        "site_maintenance_mode": get_bool_setting("maintenance_mode", False),
        "site_announcement": get_setting("announcement", ""),
    }
