"""
NewsPilot AI Django base settings.
Security defaults enforce strict workspace isolation, encrypted tokens,
JWT rotation, rate limiting, and explicit CORS allowlists.
"""
from datetime import timedelta
from pathlib import Path
import os
import secrets
import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    raw = os.getenv(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or secrets.token_urlsafe(48)
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
    # NewsPilot AI domain apps
    "apps.accounts",
    "apps.workspaces",
    "apps.sources",
    "apps.news",
    "apps.ai_agents",
    "apps.templates",
    "apps.media",
    "apps.videos",
    "apps.instagram",
    "apps.publishing",
    "apps.automation",
    "apps.analytics",
    "apps.notifications",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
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
            ],
        },
    },
]

# Database — SQLite fallback for quick local dev, Neon PostgreSQL in production
DATABASE_URL = os.getenv("DATABASE_URL", "")
if DATABASE_URL:
    DATABASES = {
        "default": dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=60,
            conn_health_checks=True,
            ssl_require=env_bool("DB_SSL_REQUIRE", True),
        )
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "local_media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# CORS & CSRF
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")
CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS",
    "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173",
)
CSRF_TRUSTED_ORIGINS = env_list(
    "CSRF_TRUSTED_ORIGINS",
    "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173",
)
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_HEADERS = [
    "accept",
    "authorization",
    "content-type",
    "origin",
    "user-agent",
    "x-csrftoken",
    "x-requested-with",
    "x-workspace-id",
]

# DRF Configuration
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": (
        "rest_framework.permissions.IsAuthenticated",
    ),
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {
        "anon": "60/minute",
        "user": "240/minute",
        "ai_generation": "20/minute",
        "auth": "15/minute",
        "worker": "180/minute",
    },
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "ALGORITHM": "HS256",
    "AUTH_HEADER_TYPES": ("Bearer",),
}

# HttpOnly refresh token cookie settings (cross-site production uses SameSite=None + Secure)
JWT_REFRESH_COOKIE_NAME = os.getenv("JWT_REFRESH_COOKIE_NAME", "np_refresh_token")
JWT_REFRESH_COOKIE_PATH = os.getenv("JWT_REFRESH_COOKIE_PATH", "/api/v1/auth/")
JWT_REFRESH_COOKIE_HTTPONLY = True
JWT_REFRESH_COOKIE_SECURE = env_bool("JWT_REFRESH_COOKIE_SECURE", not DEBUG)
JWT_REFRESH_COOKIE_SAMESITE = os.getenv("JWT_REFRESH_COOKIE_SAMESITE", "Lax")
JWT_REFRESH_COOKIE_DOMAIN = os.getenv("JWT_REFRESH_COOKIE_DOMAIN") or None
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = os.getenv("CSRF_COOKIE_SAMESITE", "Lax")

SPECTACULAR_SETTINGS = {
    "TITLE": "NewsPilot AI API",
    "DESCRIPTION": "Autonomous AI news research, editorial verification, media production, and official Instagram publishing API.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# Integration Settings (all server-side only)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_DEFAULT_MODEL = os.getenv("GEMINI_DEFAULT_MODEL", "gemini-2.5-flash")
AI_DEFAULT_PROVIDER = os.getenv("AI_DEFAULT_PROVIDER", "gemini")

INSTAGRAM_APP_ID = os.getenv("INSTAGRAM_APP_ID", "")
INSTAGRAM_APP_SECRET = os.getenv("INSTAGRAM_APP_SECRET", "")
INSTAGRAM_REDIRECT_URI = os.getenv("INSTAGRAM_REDIRECT_URI", "")
INSTAGRAM_GRAPH_API_VERSION = os.getenv("INSTAGRAM_GRAPH_API_VERSION", "v22.0")
INSTAGRAM_LOGIN_MODE = os.getenv("INSTAGRAM_LOGIN_MODE", "instagram_login")
INSTAGRAM_CONFIG_ID = os.getenv("INSTAGRAM_CONFIG_ID", "").strip()
INSTAGRAM_OAUTH_SCOPES = env_list(
    "INSTAGRAM_OAUTH_SCOPES",
    "instagram_business_basic,instagram_business_content_publish",
)

FIELD_ENCRYPTION_KEY = os.getenv("FIELD_ENCRYPTION_KEY", "")

NEWS_API_KEY = os.getenv("NEWS_API_KEY", "")
GNEWS_API_KEY = os.getenv("GNEWS_API_KEY", "")
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "")
UNSPLASH_ACCESS_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "")
UNSPLASH_APP_NAME = os.getenv("UNSPLASH_APP_NAME", "IsmaNEWS")
MEDIA_DISCOVERY_CACHE_SECONDS = max(60, min(86400, int(os.getenv("MEDIA_DISCOVERY_CACHE_SECONDS", "3600"))))
MEDIA_PROVIDER_TIMEOUT_SECONDS = max(3, min(20, int(os.getenv("MEDIA_PROVIDER_TIMEOUT_SECONDS", "8"))))

CLOUDINARY_CLOUD_NAME = os.getenv("CLOUDINARY_CLOUD_NAME", "")
CLOUDINARY_API_KEY = os.getenv("CLOUDINARY_API_KEY", "")
CLOUDINARY_API_SECRET = os.getenv("CLOUDINARY_API_SECRET", "")

TTS_PROVIDER = os.getenv("TTS_PROVIDER", "edge_tts")
GOOGLE_TTS_CREDENTIALS_JSON = os.getenv("GOOGLE_TTS_CREDENTIALS_JSON", "")

WORKER_SERVICE_TOKEN = os.getenv("WORKER_SERVICE_TOKEN", "")
AUTOMATION_ENABLED = env_bool("AUTOMATION_ENABLED", False)
AUTOMATION_WORKSPACE_IDS = env_list("AUTOMATION_WORKSPACE_IDS", "")

# Instagram publishing safety gates (Dry Run defaults ON; live publish requires explicit opt-in)
DRY_RUN = env_bool("DRY_RUN", True)
ALLOW_LIVE_PUBLISHING = env_bool("ALLOW_LIVE_PUBLISHING", False)
ENABLE_SCHEDULED_LIVE_PUBLISHING = env_bool("ENABLE_SCHEDULED_LIVE_PUBLISHING", False)
MAX_PUBLISH_PER_RUN = max(1, int(os.getenv("MAX_PUBLISH_PER_RUN", "2")))
ALLOWED_PUBLISH_MEDIA_HOSTS = env_list("ALLOWED_PUBLISH_MEDIA_HOSTS", "res.cloudinary.com")
INSTAGRAM_CONTAINER_MAX_POLLS = int(os.getenv("INSTAGRAM_CONTAINER_MAX_POLLS", "18"))
INSTAGRAM_CONTAINER_POLL_SECONDS = float(os.getenv("INSTAGRAM_CONTAINER_POLL_SECONDS", "5"))

# Free-tier limits & newsroom defaults
DEFAULT_TIMEZONE = os.getenv("DEFAULT_TIMEZONE", "Asia/Kolkata")
DAILY_NEWS_LIMIT = int(os.getenv("DAILY_NEWS_LIMIT", "10"))
MAX_ARTICLES_DAILY = int(os.getenv("MAX_ARTICLES_DAILY", "120"))
MAX_AI_REQUESTS_DAILY = int(os.getenv("MAX_AI_REQUESTS_DAILY", "60"))
AI_VISUAL_METADATA_ENABLED = env_bool("AI_VISUAL_METADATA_ENABLED", False)
MAX_AI_VISUAL_METADATA_DAILY = max(0, int(os.getenv("MAX_AI_VISUAL_METADATA_DAILY", "4")))
GEMINI_MAX_503_RETRIES = max(0, min(3, int(os.getenv("GEMINI_MAX_503_RETRIES", "2"))))
GEMINI_503_RETRY_BACKOFF_SECONDS = max(0.0, min(10.0, float(os.getenv("GEMINI_503_RETRY_BACKOFF_SECONDS", "1.5"))))
GEMINI_503_COOLDOWN_SECONDS = max(15, int(os.getenv("GEMINI_503_COOLDOWN_SECONDS", "120")))
GEMINI_429_COOLDOWN_SECONDS = max(30, int(os.getenv("GEMINI_429_COOLDOWN_SECONDS", "180")))
ANALYTICS_AUTO_SYNC_INTERVAL_SECONDS = max(300, int(os.getenv("ANALYTICS_AUTO_SYNC_INTERVAL_SECONDS", "3600")))
MAX_IMAGES_DAILY = int(os.getenv("MAX_IMAGES_DAILY", "24"))
MAX_VIDEOS_DAILY = int(os.getenv("MAX_VIDEOS_DAILY", "12"))
MAX_AUTO_REELS_DAILY = max(1, min(12, int(os.getenv("MAX_AUTO_REELS_DAILY", "12"))))
MAX_AUTO_IMAGES_DAILY = max(1, min(24, int(os.getenv("MAX_AUTO_IMAGES_DAILY", "24"))))
MAX_AUTO_POSTS_DAILY = max(1, min(36, int(os.getenv("MAX_AUTO_POSTS_DAILY", "36"))))
CONTAINER_PREPARE_LEAD_MINUTES = max(5, min(120, int(os.getenv("CONTAINER_PREPARE_LEAD_MINUTES", "20"))))
CYCLE_PREPARE_LEAD_MINUTES = max(10, min(120, int(os.getenv("CYCLE_PREPARE_LEAD_MINUTES", "35"))))
MAX_MISSED_CYCLES_PER_TICK = max(1, min(2, int(os.getenv("MAX_MISSED_CYCLES_PER_TICK", "1"))))
ROLLING_24_7_NEWS = env_bool("ROLLING_24_7_NEWS", True)
MAX_VIDEO_DURATION_SECONDS = int(os.getenv("MAX_VIDEO_DURATION_SECONDS", "90"))
MAX_RETRY_ATTEMPTS = int(os.getenv("MAX_RETRY_ATTEMPTS", "3"))
MAX_UPLOAD_SIZE_BYTES = 100 * 1024 * 1024  # 100 MB video cap

# Logging with sensitive token redaction filter
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "redact_secrets": {"()": "apps.core.security.SensitiveDataFilter"},
    },
    "formatters": {
        "structured": {
            "format": "[%(asctime)s] %(levelname)s %(name)s: %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "filters": ["redact_secrets"],
            "formatter": "structured",
        },
    },
    "root": {"handlers": ["console"], "level": "INFO"},
}
