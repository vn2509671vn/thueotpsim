"""
Django settings for WebsiteThueSDTNuocNgoai.
"""
import importlib.util
import os
import sys
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent

try:
    import environ

    env = environ.Env(
        DEBUG=(bool, False),
        ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    )
    env_file = BASE_DIR / ".env"
    if env_file.exists():
        environ.Env.read_env(str(env_file))

    def _env_str(key: str, default: str = "") -> str:
        return env.str(key, default=default)

    def _env_bool(key: str, default: bool = False) -> bool:
        return env.bool(key, default=default)

    def _env_list(key: str, default: list[str] | None = None) -> list[str]:
        return env.list(key, default=default or [])
except ImportError:
    # Fallback when django-environ is not yet installed (e.g. offline check)
    try:
        from dotenv import load_dotenv

        load_dotenv(BASE_DIR / ".env")
    except ImportError:
        pass

    def _env_str(key: str, default: str = "") -> str:
        return os.environ.get(key, default)

    def _env_bool(key: str, default: bool = False) -> bool:
        val = os.environ.get(key)
        if val is None:
            return default
        return val.strip().lower() in {"1", "true", "yes", "on"}

    def _env_list(key: str, default: list[str] | None = None) -> list[str]:
        val = os.environ.get(key)
        if not val:
            return list(default or [])
        return [item.strip() for item in val.split(",") if item.strip()]


SECRET_KEY = _env_str(
    "SECRET_KEY",
    default="django-insecure-local-dev-key-change-before-production",
)

DEBUG = _env_bool("DEBUG", default=False)

ALLOWED_HOSTS = _env_list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

# Core + Foundation apps
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "core",
    "accounts",
    "wallet",
]

# Optional feature apps (automatically enabled once created by other modules)
for _optional_app in ("providers", "topup", "rental", "manage_panel"):
    if importlib.util.find_spec(_optional_app) is not None:
        INSTALLED_APPS.append(_optional_app)

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "accounts.middleware.LockedUserMiddleware",
    "accounts.middleware.MustChangePasswordMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.site_settings",
            ],
            "builtins": [
                "core.templatetags.currency",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Database: PostgreSQL via DATABASE_URL with CONN_MAX_AGE=600, or SQLite fallback
DATABASE_URL = _env_str("DATABASE_URL", default="")
if "test" in sys.argv:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }
elif DATABASE_URL:
    is_transaction_pooler = ":6543" in DATABASE_URL
    parsed_db = dj_database_url.parse(
        DATABASE_URL,
        conn_max_age=0 if is_transaction_pooler else 600,
        conn_health_checks=True,
    )
    # Ensure SSL is required for cloud PostgreSQL (Supabase, Render, etc.)
    if any(k in DATABASE_URL for k in ("supabase.com", "supabase.co", "render.com")) or "sslmode=require" in DATABASE_URL:
        parsed_db.setdefault("OPTIONS", {})["sslmode"] = "require"

    # Transaction pooler (e.g. Supabase port 6543) does not support server-side cursors
    if is_transaction_pooler or _env_bool("DISABLE_SERVER_SIDE_CURSORS", default=False):
        parsed_db["DISABLE_SERVER_SIDE_CURSORS"] = True

    DATABASES = {"default": parsed_db}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

# Password hashing: Fast MD5 during tests, Argon2 first in production
if "test" in sys.argv:
    PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ]
else:
    PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.Argon2PasswordHasher",
        "django.contrib.auth.hashers.PBKDF2PasswordHasher",
        "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
        "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
    ]

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

AUTH_USER_MODEL = "accounts.User"

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"

# Internationalization
LANGUAGE_CODE = "vi"
TIME_ZONE = "Asia/Ho_Chi_Minh"
USE_I18N = True
USE_TZ = True

# Static files (WhiteNoise)
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Cache (used by django-ratelimit)
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "unique-snowflake",
    }
}
SILENCED_SYSTEM_CHECKS = ["django_ratelimit.E003", "django_ratelimit.W001"]

# Security headers in production
if not DEBUG:
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    X_FRAME_OPTIONS = "DENY"
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

# Application-specific settings
ADMIN_URL_PATH = _env_str("ADMIN_URL_PATH", default="admin/").lstrip("/")
if ADMIN_URL_PATH and not ADMIN_URL_PATH.endswith("/"):
    ADMIN_URL_PATH += "/"

TICK_TOKEN = _env_str("TICK_TOKEN", default="")

FIVESIM_API_KEY = _env_str("FIVESIM_API_KEY", default="")
FIVESIM_COUNTRY = _env_str("FIVESIM_COUNTRY", default="usa")
FIVESIM_OPERATOR = _env_str("FIVESIM_OPERATOR", default="any")
FIVESIM_PRODUCT = _env_str("FIVESIM_PRODUCT", default="roblox")

CARD_PARTNER_ID = _env_str("CARD_PARTNER_ID", default="")
CARD_PARTNER_KEY = _env_str("CARD_PARTNER_KEY", default="")
CARD_API_BASE = _env_str("CARD_API_BASE", default="")
CARD_CALLBACK_URL = _env_str("CARD_CALLBACK_URL", default="")

FERNET_KEY = _env_str("FERNET_KEY", default="")
SENTRY_DSN = _env_str("SENTRY_DSN", default="")

if SENTRY_DSN:
    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=SENTRY_DSN,
            traces_sample_rate=0.1,
            send_default_pii=False,
        )
    except ImportError:
        pass
