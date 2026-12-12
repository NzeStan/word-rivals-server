"""Word Rivals server: django-word-battle (from PyPI) + accounts. Everything sensitive comes from the environment.

Runs on Render (see render.yaml) or anywhere else that sets the same environment variables.
"""
import os
from datetime import timedelta
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    """A blank value counts as unset, so optional fields left empty in a dashboard fall back to the default."""
    value = os.environ.get(name)
    return default if value is None or value == "" else value


def env_bool(name, default=False):
    return env(name, str(default)).lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [x.strip() for x in env(name, default).split(",") if x.strip()]


DEBUG = env_bool("DEBUG", False)
SECRET_KEY = env("SECRET_KEY") or ("dev-only-insecure-key" if DEBUG else None)
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY must be set when DEBUG is off")
# Render sets RENDER_EXTERNAL_HOSTNAME / RENDER_EXTERNAL_URL for web services (e.g. word-rivals-api.onrender.com).
RENDER_HOST = env("RENDER_EXTERNAL_HOSTNAME", "")
RENDER_URL = env("RENDER_EXTERNAL_URL", "")
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1") + ([RENDER_HOST] if RENDER_HOST else [])
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS") + ([RENDER_URL] if RENDER_URL else [])

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    "channels",
    "word_battle",
    "accounts",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves the admin's CSS/JS
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]

DATABASES = {"default": dj_database_url.parse(
    env("DATABASE_URL", "postgres://wb:wb@localhost:5432/word_battle"), conn_max_age=60, conn_health_checks=True)}

# Redis is optional. Without it (one web process), the cache and live-match messages stay in memory.
# Render Key Value gives a host and port; anywhere else, set REDIS_URL.
REDIS_URL = env("REDIS_URL") or (f"redis://{env('REDIS_HOST')}:{env('REDIS_PORT', '6379')}/0" if env("REDIS_HOST") else "")
if REDIS_URL:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
    # redis-py >= 8 defaults socket_timeout to 5s, the same as channels_redis' 5s BZPOPMIN: idle sockets would
    # crash with "Timeout reading". Give the channel layer a longer socket timeout.
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels_redis.core.RedisChannelLayer", "CONFIG": {
        "hosts": [{"address": REDIS_URL, "socket_timeout": 30, "socket_connect_timeout": 5}],
        "capacity": 1500, "expiry": 30}}}
else:
    # Single-process mode: fine for one web instance. Add Redis before running two or more.
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer", "CONFIG": {"capacity": 1500}}}
    # The engine warns that the in-memory layer doesn't work across processes. That's expected here
    # (one web instance, timers in the same process), so hide it until Redis is added.
    SILENCED_SYSTEM_CHECKS = ["word_battle.W002"]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "word_battle.api.exceptions.exception_handler",
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.AnonRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"anon": "60/min", "auth": "10/min"},
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(env("JWT_ACCESS_MINUTES", "15"))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=int(env("JWT_REFRESH_DAYS", "30"))),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
}

GAME_NAME = env("GAME_NAME", "Word Rivals")
# Public address of this server, e.g. https://api.example.com (sign-in callbacks, email and embed links).
PUBLIC_URL = (env("PUBLIC_URL") or RENDER_URL).rstrip("/")
# Who runs the game, for the privacy policy and terms pages.
OPERATOR_NAME = env("OPERATOR_NAME", GAME_NAME)
APP_SCHEME = env("APP_SCHEME", "wordrivals")  # the mobile app's deep-link scheme
SPECTACULAR_SETTINGS = {
    "TITLE": f"{GAME_NAME} API", "VERSION": "1.0.0", "SERVE_INCLUDE_SCHEMA": False,
    "ENUM_NAME_OVERRIDES": {"BotLevelEnum": "word_battle.api.serializers.BOT_LEVELS"},
}

WORD_BATTLE = {
    "GAME_NAME": GAME_NAME,
    "GAME_SLUG": env("GAME_SLUG", "word-rivals"),
    "SUPPORT_EMAIL": env("SUPPORT_EMAIL", ""),
    "PUBLIC_URL": PUBLIC_URL,
    # No Celery by default: the worker runs `manage.py wb_worker` (timers, matchmaking, tournaments) and
    # everything else runs inline. Set ASYNC_TASKS=1 and BOT_EXECUTION=celery if you add Celery later.
    "ASYNC_TASKS": env_bool("ASYNC_TASKS", False),
    "BOT_EXECUTION": env("BOT_EXECUTION", "inline"),
    "NOTIFICATION_BACKEND": env("NOTIFICATION_BACKEND", "word_battle.services.notifications.AutoBackend"),
    "EXPO": {"ACCESS_TOKEN": env("EXPO_ACCESS_TOKEN", "")},
    "TOURNAMENTS": {
        "ORGANIZERS_REQUIRE_APPROVAL": env_bool("ORGANIZERS_REQUIRE_APPROVAL", True),
        "JOIN_URL": env("TOURNAMENT_JOIN_URL", f"{APP_SCHEME}://tournament/{{code}}" if APP_SCHEME else ""),
    },
    "WEBHOOKS": {"ALLOW_HTTP": env_bool("WEBHOOKS_ALLOW_HTTP", DEBUG),
                 "ALLOW_PRIVATE_URLS": env_bool("WEBHOOKS_ALLOW_PRIVATE_URLS", False)},
    "FCM": {"PROJECT_ID": env("FCM_PROJECT_ID", ""), "SERVICE_ACCOUNT_FILE": env("FCM_SERVICE_ACCOUNT_FILE")},
    "GOOGLE_PLAY": {
        "PACKAGE_NAME": env("GOOGLE_PLAY_PACKAGE_NAME", ""),
        "SERVICE_ACCOUNT_FILE": env("GOOGLE_PLAY_SERVICE_ACCOUNT_FILE"),
        "PUBSUB_AUDIENCE": env("GOOGLE_PLAY_PUBSUB_AUDIENCE"),
        "PUBSUB_SERVICE_ACCOUNT_EMAIL": env("GOOGLE_PLAY_PUBSUB_SERVICE_ACCOUNT_EMAIL"),
    },
    "APPLE": {
        "BUNDLE_ID": env("APPLE_BUNDLE_ID", ""),
        "ROOT_CERTIFICATES": env_list("APPLE_ROOT_CERTIFICATES"),
        "ALLOWED_ENVIRONMENTS": env_list("APPLE_ALLOWED_ENVIRONMENTS", "Production,Sandbox"),
    },
}

# Celery
CELERY_BROKER_URL = env("CELERY_BROKER_URL", REDIS_URL or "redis://localhost:6379/0")
CELERY_RESULT_BACKEND = None
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 4
CELERY_TIMEZONE = TIME_ZONE

# Email (verification / password reset)
EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", f"{GAME_NAME} <no-reply@example.com>")
# Where email links point. By default this server's own /account/ pages, which also offer "Open in app".
FRONTEND_URL = env("FRONTEND_URL", f"{PUBLIC_URL}/account" if PUBLIC_URL else "http://localhost:8000/account")

# Google / GitHub sign-in. Leave a provider's ID empty to hide its button.
SOCIAL_AUTH = {
    "google": {"CLIENT_ID": env("GOOGLE_CLIENT_ID", ""), "CLIENT_SECRET": env("GOOGLE_CLIENT_SECRET", "")},
    "github": {"CLIENT_ID": env("GITHUB_CLIENT_ID", ""), "CLIENT_SECRET": env("GITHUB_CLIENT_SECRET", "")},
}
# Extra Google client IDs whose ID tokens are accepted (native Android/iOS sign-in).
GOOGLE_ID_TOKEN_AUDIENCES = env_list("GOOGLE_ID_TOKEN_AUDIENCES")
# Where a finished sign-in may send the browser back to (prefix match).
SOCIAL_AUTH_REDIRECT_URIS = env_list("SOCIAL_AUTH_REDIRECT_URIS", f"{APP_SCHEME}://") + (
    ["exp://", "http://localhost", "http://127.0.0.1"] if DEBUG else [])
SOCIAL_AUTH_APP_SCHEMES = sorted({u.split("://")[0] for u in SOCIAL_AUTH_REDIRECT_URIS} - {"http", "https"})

# Security (production)
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SECURE_REDIRECT_EXEMPT = [r"^api/v1/health/"]  # the platform's health checks may come over plain HTTP
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(env("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "same-origin"
    X_FRAME_OPTIONS = "DENY"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    "loggers": {"django.request": {"level": "WARNING"}, "word_battle": {"level": env("LOG_LEVEL", "INFO")}},
}

if env("SENTRY_DSN"):
    import sentry_sdk

    sentry_sdk.init(dsn=env("SENTRY_DSN"), traces_sample_rate=float(env("SENTRY_TRACES", "0.0")),
                    send_default_pii=False)
