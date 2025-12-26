"""Production settings.

This module intentionally keeps `campus_trading/settings.py` untouched to avoid
breaking local development. Use this in production via:

  DJANGO_SETTINGS_MODULE=campus_trading.settings_prod

All secrets and host-related settings should be provided via environment vars.
"""

from .settings import *  # noqa: F403

import os


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_list(name: str, default: list[str]) -> list[str]:
    value = os.environ.get(name)
    if value is None:
        return default
    # comma-separated
    items = [item.strip() for item in value.split(",")]
    return [item for item in items if item]


DEBUG = _env_bool("DJANGO_DEBUG", False)

# Must be set in production
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "xrUWMlKEpQLyoD36EqHlXAsi6tWWYD1kCghjNEtA_KTcms99yJJs5_p-uiHyN9zW")

# Hosts / origins
ALLOWED_HOSTS = _env_list("DJANGO_ALLOWED_HOSTS", ["47.110.79.46"])
CSRF_TRUSTED_ORIGINS = _env_list("DJANGO_CSRF_TRUSTED_ORIGINS", [])

# Static collection target (for Nginx)
STATIC_ROOT = BASE_DIR / "staticfiles"  # noqa: F405

# If you terminate TLS at Nginx and proxy to uWSGI, set this to true.
USE_HTTPS = _env_bool("DJANGO_USE_HTTPS", False)

if USE_HTTPS:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = _env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = _env_bool("DJANGO_HSTS_INCLUDE_SUBDOMAINS", True)
    SECURE_HSTS_PRELOAD = _env_bool("DJANGO_HSTS_PRELOAD", True)

# Basic hardening (safe defaults)
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# Fail-fast for common production mistakes
if not DEBUG:
    if not SECRET_KEY:
        raise RuntimeError("DJANGO_SECRET_KEY is required when DEBUG=0")
    if not ALLOWED_HOSTS:
        raise RuntimeError("DJANGO_ALLOWED_HOSTS is required when DEBUG=0")

# Ensure 500s log tracebacks in production (uWSGI captures stdout/stderr into uwsgi.log)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
        },
    },
    "loggers": {
        "django.request": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },
    },
}
