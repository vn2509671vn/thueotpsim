from django.db import migrations

from core.models import DEFAULT_SITE_SETTINGS


def seed_settings(apps, schema_editor):
    SiteSetting = apps.get_model("core", "SiteSetting")
    for key, value in DEFAULT_SITE_SETTINGS.items():
        SiteSetting.objects.get_or_create(key=key, defaults={"value": value})


def unseed_settings(apps, schema_editor):
    SiteSetting = apps.get_model("core", "SiteSetting")
    SiteSetting.objects.filter(key__in=list(DEFAULT_SITE_SETTINGS.keys())).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_settings, unseed_settings),
    ]
