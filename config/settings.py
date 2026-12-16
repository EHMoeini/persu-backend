"""Django settings for the Persu backend."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from corsheaders.defaults import default_headers
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} must be an integer.") from exc


def env_list(name: str, default: str = "") -> list[str]:
    value = os.getenv(name, default)
    return [item.strip() for item in value.split(",") if item.strip()]


# Render sets this automatically for every web service.
RENDER_EXTERNAL_HOSTNAME = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()


# ---------------------------------------------------------------------------
# Test deployment defaults
# ---------------------------------------------------------------------------
# These values make the repository runnable as a production-like test stack
# without an .env file. They are intentionally NOT production secrets. Override
# them with environment variables for any shared or public deployment. See
# .env.production.example for the full override list.
DEBUG = env_bool("DJANGO_DEBUG", False)

_TEST_DEPLOYMENT_SECRET_KEY = (
    "G2JbZTRyHp8woT3u55MvzXeobq-4iX69FWtGEvUjYkuSZ0PRnaI0QLOkmf2pf6l9"
)
_TEST_DEPLOYMENT_AUTH_JWT_SECRET = (
    "NxIVFqDbxSw40CVuy2Q7A1coh2AM6VN1TeKov-ViCMGRknFNCllYsDaoeER1CTTv"
)

_DJANGO_SECRET_FROM_ENV = os.getenv("DJANGO_SECRET_KEY", "").strip()
_AUTH_JWT_SECRET_FROM_ENV = os.getenv("AUTH_JWT_SECRET", "").strip()

if bool(_DJANGO_SECRET_FROM_ENV) != bool(_AUTH_JWT_SECRET_FROM_ENV):
    raise ImproperlyConfigured(
        "Set both DJANGO_SECRET_KEY and AUTH_JWT_SECRET, or neither to use the "
        "test deployment defaults."
    )

SECRET_KEY = _DJANGO_SECRET_FROM_ENV or _TEST_DEPLOYMENT_SECRET_KEY
AUTH_JWT_SECRET = _AUTH_JWT_SECRET_FROM_ENV or _TEST_DEPLOYMENT_AUTH_JWT_SECRET

if not DEBUG and len(SECRET_KEY) < 32:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be at least 32 characters when DJANGO_DEBUG is false."
    )

if len(AUTH_JWT_SECRET) < 32:
    raise ImproperlyConfigured(
        "AUTH_JWT_SECRET must be at least 32 characters for HS256."
    )

if SECRET_KEY == AUTH_JWT_SECRET:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY and AUTH_JWT_SECRET must differ.")

_default_allowed_hosts = (
    "localhost,127.0.0.1,testserver,api.persu.fpna.ir,persu.fpna.ir,192.168.6.222"
)
if RENDER_EXTERNAL_HOSTNAME:
    _default_allowed_hosts = f"{_default_allowed_hosts},{RENDER_EXTERNAL_HOSTNAME}"

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", _default_allowed_hosts)

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "drf_spectacular",
    "drf_spectacular_sidecar",
    "apps.common",
    "apps.accounts",
    "apps.resources",
    "apps.reservations",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
DB_ENGINE = os.getenv("DB_ENGINE", "sqlite").strip().lower()
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

# Test-only PostgreSQL credentials; docker-compose.yml uses the same defaults.
# Override DB_PASSWORD (and the other DB_* variables) for any shared deployment.
_TEST_DEPLOYMENT_DB_PASSWORD = "fd2Sb_yRNfAqMD3dVYK-lHSNr51Ged2b"

if DATABASE_URL:
    # Render (and most hosts) provide a single PostgreSQL connection string.
    _db_url = urlparse(DATABASE_URL)
    if _db_url.scheme not in {"postgres", "postgresql"}:
        raise ImproperlyConfigured(
            "DATABASE_URL must be a PostgreSQL connection string."
        )

    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(_db_url.path.lstrip("/")),
            "USER": unquote(_db_url.username or ""),
            "PASSWORD": unquote(_db_url.password or ""),
            "HOST": _db_url.hostname or "",
            "PORT": str(_db_url.port or "5432"),
            "CONN_MAX_AGE": env_int("DB_CONN_MAX_AGE", 60),
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": {
                key: values[-1]
                for key, values in parse_qs(_db_url.query).items()
            },
        }
    }
elif DB_ENGINE in {"postgres", "postgresql"}:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("DB_NAME", "persu"),
            "USER": os.getenv("DB_USER", "persu"),
            "PASSWORD": os.getenv("DB_PASSWORD", _TEST_DEPLOYMENT_DB_PASSWORD),
            "HOST": os.getenv("DB_HOST", "127.0.0.1"),
            "PORT": os.getenv("DB_PORT", "5432"),
            "CONN_MAX_AGE": env_int("DB_CONN_MAX_AGE", 60),
            "CONN_HEALTH_CHECKS": True,
        }
    }
elif DB_ENGINE == "sqlite":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.getenv("SQLITE_PATH", str(BASE_DIR / "db.sqlite3")),
            "OPTIONS": {"timeout": 20},
            "CONN_HEALTH_CHECKS": True,
        }
    }
else:
    raise ImproperlyConfigured(
        "DB_ENGINE must be 'sqlite' or 'postgresql'."
    )

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Cache (Redis is recommended for multi-worker production deployments)
# ---------------------------------------------------------------------------
REDIS_URL = os.getenv("REDIS_URL", "").strip()

if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "persu-local",
        }
    }

# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"

AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]

# Argon2id for new passwords; PBKDF2 verifies legacy hashes.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------
# Collection endpoints return a page-number paginated envelope. Clients may
# request a different page size with ``?page_size=`` up to the maximum below.
API_PAGE_SIZE = env_int("API_PAGE_SIZE", 20)
API_MAX_PAGE_SIZE = env_int("API_MAX_PAGE_SIZE", 100)

if API_PAGE_SIZE <= 0:
    raise ImproperlyConfigured("API_PAGE_SIZE must be positive.")
if API_MAX_PAGE_SIZE < API_PAGE_SIZE:
    raise ImproperlyConfigured(
        "API_MAX_PAGE_SIZE must be greater than or equal to API_PAGE_SIZE."
    )

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.accounts.authentication.BearerAuthentication",
    ],
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.DefaultPagination",
    "PAGE_SIZE": API_PAGE_SIZE,
    "DEFAULT_PERMISSION_CLASSES": [
        "apps.accounts.permissions.IsAuthenticatedUser",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.common.exceptions.api_exception_handler",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
    "DEFAULT_THROTTLE_RATES": {
        "auth_check": "10/min",
        "auth_login": "5/min",
        "auth_register": "5/min",
        "auth_refresh": "20/min",
        "auth_logout": "30/min",
        "auth_otp_send": "5/min",
        "auth_otp_verify": "10/min",
        "payment_callback": "120/min",
    },
}

# ---------------------------------------------------------------------------
# API documentation (OpenAPI 3, Swagger UI, ReDoc)
# ---------------------------------------------------------------------------
SPECTACULAR_SETTINGS = {
    "TITLE": "Persu API",
    "DESCRIPTION": (
        "Phone-based authentication, facility search, sports-field "
        "reservations, and server-verified payments.\n\n"
        "**Authentication:** protected endpoints accept "
        "`Authorization: Bearer <accessToken>`. Obtain an access token from "
        "`POST /auth/login` or `POST /auth/register`, then use the Swagger UI "
        "**Authorize** button. Refresh tokens are opaque credentials and are only "
        "accepted by `POST /auth/refresh` and `POST /auth/logout`.\n\n"
        "**Reservations:** booking dates are Jalali `YYYY-MM-DD`; times are "
        "local to `RESERVATION_TIMEZONE` (Asia/Tehran by default) and stored as "
        "UTC. A reservation is `pending_payment` until a signed payment callback "
        "is verified server-side. See the Reservations and Payments tags.\n\n"
        "**Errors:** failed requests use a consistent envelope: "
        '`{"error": {"code": "...", "message": "..."}}`. Validation failures '
        "return `400` with code `validation_error`; malformed JSON also returns "
        "`400` with code `invalid_json`. Unknown routes return `404` with code "
        "`not_found`, and unsupported methods return `405` with code "
        "`method_not_allowed`.\n\n"
        "API routes do not use trailing slashes; the documentation routes do."
    ),
    "VERSION": "1.0.0",
    "SERVERS": [{"url": "/", "description": "Current deployment origin"}],
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_AUTHENTICATION": [],
    "SWAGGER_UI_SETTINGS": {
        "deepLinking": True,
        "persistAuthorization": True,
        "displayOperationId": False,
        "filter": True,
    },
    # Serve Swagger UI and ReDoc assets from this deployment instead of a CDN.
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "REDOC_DIST": "SIDECAR",
    "TAGS": [
        {
            "name": "Health",
            "description": "Deployment liveness checks.",
        },
        {
            "name": "Authentication",
            "description": (
                "Phone/password authentication, single-use OTP verification, "
                "token rotation, and logout. Public routes; CORS is enabled "
                "for `/auth/*` and `/api/*`."
            ),
        },
        {
            "name": "Profile",
            "description": "Authenticated user profile access and updates.",
        },
        {
            "name": "Facilities",
            "description": "Public facility search and availability.",
        },
        {
            "name": "Reservations",
            "description": (
                "Authenticated facility booking, listing, cancellation, and "
                "the Jalali/Tehran-time boundary for reservation times."
            ),
        },
        {
            "name": "Payments",
            "description": (
                "Payment initiation is part of reservation creation. Signed "
                "callbacks verify payments server-side; payment status is "
                "separate from reservation status."
            ),
        },
    ],
}

# ---------------------------------------------------------------------------
# Reservations and payments
# ---------------------------------------------------------------------------
# Booking times are interpreted in this timezone at the API boundary and stored
# as UTC. The Jalali calendar is used only for request/response representation.
RESERVATION_TIMEZONE = os.getenv("RESERVATION_TIMEZONE", "Asia/Tehran").strip()
try:
    ZoneInfo(RESERVATION_TIMEZONE)
except (ZoneInfoNotFoundError, ValueError) as exc:
    raise ImproperlyConfigured(
        "RESERVATION_TIMEZONE must be a valid IANA timezone, "
        "for example Asia/Tehran."
    ) from exc
RESERVATION_PAYMENT_TTL_MINUTES = env_int(
    "RESERVATION_PAYMENT_TTL_MINUTES", 15
)
RESERVATION_MAX_SESSIONS = env_int("RESERVATION_MAX_SESSIONS", 12)
RESERVATION_MAX_PLAYERS = env_int("RESERVATION_MAX_PLAYERS", 100)
RESERVATION_PAYMENT_REDIRECT_URL = os.getenv(
    "RESERVATION_PAYMENT_REDIRECT_URL",
    "http://localhost:3000/payment",
).strip()
# The mock gateway signs callbacks with this secret. It is ignored when a real
# provider is selected, but remains required for the default local adapter.
RESERVATION_PAYMENT_SECRET = os.getenv(
    "RESERVATION_PAYMENT_SECRET", SECRET_KEY
).strip()

# Payment provider selection. The API always returns a server-generated
# paymentUrl; clients must never construct provider URLs themselves.
PAYMENT_GATEWAY = os.getenv("PAYMENT_GATEWAY", "mock").strip().lower()
PAYMENT_PUBLIC_BASE_URL = os.getenv(
    "PAYMENT_PUBLIC_BASE_URL",
    "http://localhost:8000",
).strip().rstrip("/")
PAYMENT_HTTP_TIMEOUT_SECONDS = env_int("PAYMENT_HTTP_TIMEOUT_SECONDS", 15)
ZARINPAL_MERCHANT_ID = os.getenv("ZARINPAL_MERCHANT_ID", "").strip()
ZARINPAL_CALLBACK_URL = os.getenv("ZARINPAL_CALLBACK_URL", "").strip()
ZARINPAL_REQUEST_URL = os.getenv(
    "ZARINPAL_REQUEST_URL",
    "https://payment.zarinpal.com/pg/v4/payment/request.json",
).strip()
ZARINPAL_VERIFY_URL = os.getenv(
    "ZARINPAL_VERIFY_URL",
    "https://payment.zarinpal.com/pg/v4/payment/verify.json",
).strip()
ZARINPAL_START_PAY_URL = os.getenv(
    "ZARINPAL_START_PAY_URL",
    "https://payment.zarinpal.com/pg/StartPay",
).strip()
ZARINPAL_DESCRIPTION = os.getenv(
    "ZARINPAL_DESCRIPTION", "Persu facility reservation"
).strip()

if RESERVATION_PAYMENT_TTL_MINUTES <= 0:
    raise ImproperlyConfigured(
        "RESERVATION_PAYMENT_TTL_MINUTES must be positive."
    )
if RESERVATION_MAX_SESSIONS <= 0:
    raise ImproperlyConfigured("RESERVATION_MAX_SESSIONS must be positive.")
if RESERVATION_MAX_PLAYERS <= 0:
    raise ImproperlyConfigured("RESERVATION_MAX_PLAYERS must be positive.")
if len(RESERVATION_PAYMENT_SECRET) < 32:
    raise ImproperlyConfigured(
        "RESERVATION_PAYMENT_SECRET must be at least 32 characters."
    )
if PAYMENT_GATEWAY not in {"mock", "zarinpal"}:
    raise ImproperlyConfigured(
        "PAYMENT_GATEWAY must be either 'mock' or 'zarinpal'."
    )
_public_payment_url = urlparse(PAYMENT_PUBLIC_BASE_URL)
if (
    _public_payment_url.scheme not in {"http", "https"}
    or not _public_payment_url.netloc
):
    raise ImproperlyConfigured(
        "PAYMENT_PUBLIC_BASE_URL must be an absolute http(s) URL, "
        "for example https://api.persu.fpna.ir."
    )
if PAYMENT_HTTP_TIMEOUT_SECONDS <= 0:
    raise ImproperlyConfigured(
        "PAYMENT_HTTP_TIMEOUT_SECONDS must be positive."
    )
if PAYMENT_GATEWAY == "zarinpal":
    if not ZARINPAL_MERCHANT_ID:
        raise ImproperlyConfigured(
            "ZARINPAL_MERCHANT_ID is required when PAYMENT_GATEWAY=zarinpal."
        )
    if len(ZARINPAL_MERCHANT_ID) != 36:
        raise ImproperlyConfigured(
            "ZARINPAL_MERCHANT_ID must be the 36-character merchant id."
        )
    if not ZARINPAL_CALLBACK_URL:
        raise ImproperlyConfigured(
            "ZARINPAL_CALLBACK_URL is required when PAYMENT_GATEWAY=zarinpal."
        )

# Access JWT settings.
AUTH_JWT = {
    "ALGORITHM": "HS256",
    "SECRET": AUTH_JWT_SECRET,
    "ISSUER": os.getenv("AUTH_JWT_ISSUER", "http://localhost:8000"),
    "AUDIENCE": os.getenv("AUTH_JWT_AUDIENCE", "http://localhost:3000"),
    "ACCESS_TOKEN_TTL_SECONDS": env_int("AUTH_ACCESS_TOKEN_TTL_SECONDS", 15 * 60),
}
AUTH_REFRESH_TOKEN_TTL_SECONDS = env_int(
    "AUTH_REFRESH_TOKEN_TTL_SECONDS", 30 * 24 * 60 * 60
)

if AUTH_JWT["ACCESS_TOKEN_TTL_SECONDS"] <= 0:
    raise ImproperlyConfigured("AUTH_ACCESS_TOKEN_TTL_SECONDS must be positive.")
if AUTH_REFRESH_TOKEN_TTL_SECONDS <= 0:
    raise ImproperlyConfigured("AUTH_REFRESH_TOKEN_TTL_SECONDS must be positive.")

# OTP challenges are stored hashed with a short TTL and a bounded number of
# verification attempts. The mock provider keeps local development usable; set
# SMS_PROVIDER=kavenegar and provide the Kavenegar credentials in production.
AUTH_OTP_MOCK_CODE = os.getenv("AUTH_OTP_MOCK_CODE", "123456").strip()
AUTH_OTP_TTL_SECONDS = env_int("AUTH_OTP_TTL_SECONDS", 120)
AUTH_OTP_MAX_ATTEMPTS = env_int("AUTH_OTP_MAX_ATTEMPTS", 5)
SMS_PROVIDER = os.getenv("SMS_PROVIDER", "mock").strip().lower()
SMS_REQUEST_TIMEOUT_SECONDS = env_int("SMS_REQUEST_TIMEOUT_SECONDS", 10)
KAVENEGAR_API_KEY = os.getenv("KAVENEGAR_API_KEY", "").strip()
KAVENEGAR_SENDER = os.getenv("KAVENEGAR_SENDER", "").strip()
KAVENEGAR_OTP_TEMPLATE = os.getenv("KAVENEGAR_OTP_TEMPLATE", "").strip()
KAVENEGAR_OTP_MESSAGE = os.getenv(
    "KAVENEGAR_OTP_MESSAGE",
    "کد ورود شما به Persu: {code}",
).strip()

if not AUTH_OTP_MOCK_CODE:
    raise ImproperlyConfigured("AUTH_OTP_MOCK_CODE must not be empty.")
if AUTH_OTP_TTL_SECONDS <= 0:
    raise ImproperlyConfigured("AUTH_OTP_TTL_SECONDS must be positive.")
if AUTH_OTP_MAX_ATTEMPTS <= 0:
    raise ImproperlyConfigured("AUTH_OTP_MAX_ATTEMPTS must be positive.")
if SMS_REQUEST_TIMEOUT_SECONDS <= 0:
    raise ImproperlyConfigured("SMS_REQUEST_TIMEOUT_SECONDS must be positive.")
if SMS_PROVIDER not in {"mock", "kavenegar"}:
    raise ImproperlyConfigured(
        "SMS_PROVIDER must be either 'mock' or 'kavenegar'."
    )
if SMS_PROVIDER == "kavenegar":
    if not KAVENEGAR_API_KEY or not KAVENEGAR_SENDER:
        raise ImproperlyConfigured(
            "KAVENEGAR_API_KEY and KAVENEGAR_SENDER are required when "
            "SMS_PROVIDER=kavenegar."
        )
    if not KAVENEGAR_OTP_TEMPLATE and "{code}" not in KAVENEGAR_OTP_MESSAGE:
        raise ImproperlyConfigured(
            "KAVENEGAR_OTP_MESSAGE must contain {code} when no OTP template "
            "is configured."
        )

# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------
# Browser CORS applies to both the resource API and the auth API so the
# frontend can call /auth/* and /api/* directly.
_default_cors_origins = (
    "http://localhost:3000,"
    "http://127.0.0.1:3000,"
    "https://persu.fpna.ir,"
    "http://persu.fpna.ir:3000,"
    "http://192.168.6.222:3000"
)
CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS",
    _default_cors_origins,
)
CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https?://(?:[a-zA-Z0-9-]+\.)*fpna\.ir(?::\d+)?$",
    r"^https?://(?:localhost|127\.0\.0\.1)(?::\d+)?$",
]
CORS_ALLOW_ALL_ORIGINS = env_bool("CORS_ALLOW_ALL_ORIGINS", False)
CORS_ALLOW_CREDENTIALS = False
# Keep django-cors-headers' safe defaults and add the headers the frontend
# sends on every request. Header matching is case-insensitive.
CORS_ALLOW_HEADERS = [
    *default_headers,
    "x-app-version",
    "x-platform",
    "x-client-locale",
    "x-seconds-from-utc",
    "x-device-id",
    "x-device-info",
]
CORS_ALLOW_METHODS = [
    "GET",
    "POST",
    "PUT",
    "PATCH",
    "DELETE",
    "OPTIONS",
]
CORS_URLS_REGEX = r"^/(?:api|auth)"

# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------
# The test deployment runs over plain HTTP on localhost. Enable the HTTPS
# settings below (or set the matching environment variables) once TLS is
# terminated by a trusted proxy or load balancer.
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", False)
# Allow internal load-balancer health checks without an HTTPS redirect.
SECURE_REDIRECT_EXEMPT = [r"^healthz$"]
SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", SECURE_SSL_REDIRECT)
CSRF_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", SECURE_SSL_REDIRECT)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

SECURE_HSTS_SECONDS = env_int("DJANGO_SECURE_HSTS_SECONDS", 0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG and SECURE_HSTS_SECONDS > 0
SECURE_HSTS_PRELOAD = not DEBUG and SECURE_HSTS_SECONDS > 0

if env_bool("DJANGO_BEHIND_PROXY", bool(RENDER_EXTERNAL_HOSTNAME)):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = True

_default_csrf_origins = (
    "http://localhost:8000,"
    "http://127.0.0.1:8000,"
    "https://persu.fpna.ir,"
    "https://api.persu.fpna.ir,"
    "http://persu.fpna.ir:3000,"
    "http://api.persu.fpna.ir:8000,"
    "http://192.168.6.222:3000,"
    "http://192.168.6.222:8000"
)
if RENDER_EXTERNAL_HOSTNAME:
    _default_csrf_origins = (
        f"{_default_csrf_origins},https://{RENDER_EXTERNAL_HOSTNAME}"
    )

CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", _default_csrf_origins)

# ---------------------------------------------------------------------------
# Internationalization / static files
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedManifestStaticFilesStorage"
            if not DEBUG
            else "django.contrib.staticfiles.storage.StaticFilesStorage"
        ),
    },
}
WHITENOISE_MAX_AGE = 0 if DEBUG else 31536000

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_LEVEL = os.getenv("DJANGO_LOG_LEVEL", "INFO").upper()

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": LOG_LEVEL,
    },
    "loggers": {
        "django.request": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
        "apps": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
    },
}
