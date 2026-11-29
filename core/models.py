from django.db import models

DEFAULT_SITE_SETTINGS = {
    "rent_price_vnd": "30000",
    "fivesim_low_balance_alert": "100",
    "max_cost_rub": "50",
    "discord_contact": "@thangtgm",
    "maintenance_mode": "false",
    "announcement": "",
    "rub_to_vnd_rate": "350",
}


class SiteSetting(models.Model):
    key = models.CharField("Khóa", max_length=100, primary_key=True)
    value = models.TextField("Giá trị", blank=True, default="")
    updated_at = models.DateTimeField("Cập nhật lúc", auto_now=True)

    class Meta:
        verbose_name = "Cấu hình hệ thống"
        verbose_name_plural = "Cấu hình hệ thống"
        ordering = ["key"]

    def __str__(self) -> str:
        return f"{self.key}={self.value}"


def get_setting(key: str, default=None):
    """Fetch a SiteSetting value by key, falling back to default or DEFAULT_SITE_SETTINGS."""
    fallback = DEFAULT_SITE_SETTINGS.get(key) if default is None else default
    try:
        obj = SiteSetting.objects.filter(key=key).only("value").first()
        if obj is not None:
            return obj.value
    except Exception:
        pass
    return fallback


def get_int_setting(key: str, default: int = 0) -> int:
    raw = get_setting(key, str(default))
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def get_bool_setting(key: str, default: bool = False) -> bool:
    raw = get_setting(key, "true" if default else "false")
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def set_setting(key: str, value) -> SiteSetting:
    obj, _ = SiteSetting.objects.update_or_create(
        key=key,
        defaults={"value": str(value)},
    )
    return obj
