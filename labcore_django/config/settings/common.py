"""Settings shared by every Sparkvy process (admin site, customer portal, worker, tests).

Process-specific settings live in admin.py / portal.py; environment-specific ones in
development.py, production.py, portal_development.py, portal_production.py and test.py.
Every secret comes from the environment (.env locally); nothing secret is written here.
"""
from datetime import timedelta
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parents[2]
env = environ.Env(
    DEBUG=(bool, False),
    USE_SQLITE=(bool, False),
    DB_CONN_MAX_AGE=(int, 60),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY", default="unsafe-local-development-key-change-me")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["127.0.0.1", "localhost"])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

DJANGO_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
]
THIRD_PARTY_APPS = [
    "axes",
    "django_otp", "django_otp.plugins.otp_totp", "django_otp.plugins.otp_static",
    "rest_framework", "rest_framework_simplejwt.token_blacklist", "drf_spectacular",
]
LOCAL_APPS = [
    "apps.core", "apps.accounts", "apps.parties", "apps.items",
    "apps.files", "apps.notify", "apps.forms_builder", "apps.intake", "apps.lab", "apps.portal",
    "apps.ledger", "apps.billing", "apps.reports", "apps.api",
    # Phase 2b placeholders; no models yet.
    "apps.purchases", "apps.expenses", "apps.stock", "apps.cash_bank", "apps.integrations", "apps.tools",
]
INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# Staff (admin host) middleware. The portal uses PORTAL_MIDDLEWARE (see portal.py).
ADMIN_MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.core.middleware.RequestContextMiddleware",
    "apps.accounts.middleware.LoginRequiredMiddleware",
    "apps.accounts.middleware.IdleTimeoutMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",
]
PORTAL_MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "apps.core.middleware.RequestContextMiddleware",
    "apps.portal.middleware.PortalSecurityContextMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
MIDDLEWARE = ADMIN_MIDDLEWARE
ROOT_URLCONF = "config.urls_admin"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "apps.core.context_processors.shell_context",
    ], "builtins": ["apps.core.templatetags.ui"]},
}]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

if env("USE_SQLITE"):
    # Development fallback only. Row Level Security and its tests need PostgreSQL.
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}
else:
    # Loading settings never needs the database variables: Vercel's build reads these settings before any are set.
    # A missing value only fails when a connection is opened; the Vercel entrypoints check them on the first request.
    def _db(name):
        return env(name, default="")
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _db("DB_NAME"), "USER": _db("DB_USER"), "PASSWORD": _db("DB_PASSWORD"),
        "HOST": env("DB_HOST", default="127.0.0.1"), "PORT": env("DB_PORT", default="5432"),
        "CONN_MAX_AGE": env("DB_CONN_MAX_AGE"),
    }}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Authentication -------------------------------------------------------------------------
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",  # verifies any older hashes, then upgrades
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "core:dashboard"
LOGOUT_REDIRECT_URL = "accounts:login"

# Brute-force protection for staff login (django-axes): 5 failures -> 15 minute lock.
AXES_FAILURE_LIMIT = env.int("AXES_FAILURE_LIMIT", default=5)
AXES_COOLOFF_TIME = timedelta(minutes=env.int("AXES_COOLOFF_MINUTES", default=15))
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True
AXES_LOCKOUT_TEMPLATE = "accounts/locked.html"
AXES_IPWARE_PROXY_COUNT = env.int("AXES_PROXY_COUNT", default=0)

# Second factor for every staff login: authenticator app (TOTP) plus one-time backup codes.
OTP_TOTP_ISSUER = env("OTP_TOTP_ISSUER", default="Sparkvy Lab")
OTP_REQUIRED = env.bool("OTP_REQUIRED", default=True)

# --- Sessions and cookies ---------------------------------------------------------------------
# Host-only cookies (no SESSION_COOKIE_DOMAIN), so admin and portal sessions never mix.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 8 * 60 * 60
SESSION_IDLE_TIMEOUT_SECONDS = env.int("SESSION_IDLE_TIMEOUT_SECONDS", default=30 * 60)

# --- Security headers -------------------------------------------------------------------------
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; "
    "frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'"
)

# --- Locale -----------------------------------------------------------------------------------
LANGUAGE_CODE = "en-in"
TIME_ZONE = env("TIME_ZONE", default="Asia/Kolkata")
USE_I18N = True
USE_TZ = True

# --- Static and private files ----------------------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
PRIVATE_MEDIA_ROOT = Path(env("PRIVATE_MEDIA_ROOT", default=str(BASE_DIR / "private_media")))
SIGNED_URL_TTL_SECONDS = env.int("SIGNED_URL_TTL_SECONDS", default=300)
MAX_UPLOAD_MB = env.int("MAX_UPLOAD_MB", default=20)
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

S3_BUCKET = env("S3_BUCKET", default="")
if S3_BUCKET:
    PRIVATE_STORAGE = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": S3_BUCKET,
            "endpoint_url": env("S3_ENDPOINT_URL", default=None),
            "region_name": env("S3_REGION", default=None),
            "access_key": env("S3_ACCESS_KEY_ID", default=None),
            "secret_key": env("S3_SECRET_ACCESS_KEY", default=None),
            "default_acl": None,              # bucket stays private
            "querystring_auth": True,         # every URL is a presigned URL
            "querystring_expire": SIGNED_URL_TTL_SECONDS,
            "file_overwrite": False,
            "location": "private",
            "signature_version": "s3v4",
        },
    }
else:
    PRIVATE_STORAGE = {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": str(PRIVATE_MEDIA_ROOT), "base_url": None},
    }
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "private": PRIVATE_STORAGE,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# --- Cache, queue -----------------------------------------------------------------------------
REDIS_URL = env("REDIS_URL", default="")
if REDIS_URL:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CELERY_BROKER_URL = REDIS_URL or "memory://"
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=not REDIS_URL)
CELERY_TASK_EAGER_PROPAGATES = False
CELERY_TASK_ACKS_LATE = True
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULE = {
    "expire-form-links": {"task": "apps.intake.tasks.expire_form_links", "schedule": 60 * 60},
}

# --- Application ------------------------------------------------------------------------------
ADMIN_BASE_URL = env("ADMIN_BASE_URL", default="http://127.0.0.1:8000").rstrip("/")
PORTAL_BASE_URL = env("PORTAL_BASE_URL", default="http://127.0.0.1:8001").rstrip("/")
FORM_LINK_DEFAULT_HOURS = env.int("FORM_LINK_DEFAULT_HOURS", default=72)
PUBLIC_FORM_RATE_LIMIT_PER_MINUTE = env.int("PUBLIC_FORM_RATE_LIMIT_PER_MINUTE", default=30)

# --- Messaging providers (see apps/notify/providers) -------------------------------------------
# Payment links and GST e-invoice / e-way bill (PLAN §13.7). "test" makes no network calls.
PAYMENT_PROVIDER = env("PAYMENT_PROVIDER", default="test")          # test | razorpay | cashfree
RAZORPAY_KEY_ID = env("RAZORPAY_KEY_ID", default="")
RAZORPAY_KEY_SECRET = env("RAZORPAY_KEY_SECRET", default="")
RAZORPAY_WEBHOOK_SECRET = env("RAZORPAY_WEBHOOK_SECRET", default="")
CASHFREE_APP_ID = env("CASHFREE_APP_ID", default="")
CASHFREE_SECRET_KEY = env("CASHFREE_SECRET_KEY", default="")
CASHFREE_SANDBOX = env.bool("CASHFREE_SANDBOX", default=True)
EINVOICE_PROVIDER = env("EINVOICE_PROVIDER", default="test")        # test | gsp
GSP_BASE_URL = env("GSP_BASE_URL", default="")
GSP_CLIENT_ID = env("GSP_CLIENT_ID", default="")
GSP_CLIENT_SECRET = env("GSP_CLIENT_SECRET", default="")
GSP_USERNAME = env("GSP_USERNAME", default="")
GSP_PASSWORD = env("GSP_PASSWORD", default="")
GSP_GSTIN = env("GSP_GSTIN", default="")
WHATSAPP_PROVIDER = env("WHATSAPP_PROVIDER", default="console")   # console | meta
SMS_PROVIDER = env("SMS_PROVIDER", default="console")             # console | msg91
EMAIL_PROVIDER = env("EMAIL_PROVIDER", default="console")         # console | django (SMTP: SES, Brevo...)
# Without a real provider, "console" pretends to send only when this is on (development, tests). Otherwise it reports "not sent".
NOTIFY_SIMULATE = env.bool("NOTIFY_SIMULATE", default=False)
# Payment reminders from the nightly job. Off: reminders are sent only from the Tools page.
AUTO_REMINDERS = env.bool("AUTO_REMINDERS", default=False)
META_WA_TOKEN = env("META_WA_TOKEN", default="")
META_WA_PHONE_NUMBER_ID = env("META_WA_PHONE_NUMBER_ID", default="")
META_WA_API_VERSION = env("META_WA_API_VERSION", default="v21.0")
WA_TEMPLATE_LANGUAGE = env("WA_TEMPLATE_LANGUAGE", default="en")
MSG91_AUTH_KEY = env("MSG91_AUTH_KEY", default="")
MSG91_SENDER_ID = env("MSG91_SENDER_ID", default="")
EMAIL_HOST_USER_FOR_FROM = env("EMAIL_HOST_USER", default="")
# Gmail only sends "from" the signed-in account, so by default mail comes from that address.
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="") or (f"Sparkvy Lab <{EMAIL_HOST_USER_FOR_FROM}>" if EMAIL_HOST_USER_FOR_FROM else "Sparkvy Lab <no-reply@localhost>")
EMAIL_HOST = env("EMAIL_HOST", default="localhost")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=20)   # a slow mail server must not hang the page that sends
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
    "loggers": {"axes": {"level": "WARNING"}},
}
# Per-template provider names/ids (optional overrides of apps/notify/templates.py defaults)
for _key in ("FORM_LINK", "REPORT_READY", "DOCUMENT_SHARE"):
    globals()[f"WA_TEMPLATE_{_key}"] = env(f"WA_TEMPLATE_{_key}", default="")
    globals()[f"MSG91_TEMPLATE_{_key}"] = env(f"MSG91_TEMPLATE_{_key}", default="")


# ---------------------------------------------------------------------------- REST API for the desktop app (PLAN v2 §1, §5)
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.api.authentication.StaffJWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser", "rest_framework.parsers.MultiPartParser"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "apps.api.pagination.Pagination",
    "PAGE_SIZE": 50,
    "EXCEPTION_HANDLER": "apps.api.exceptions.problem_handler",
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.UserRateThrottle", "rest_framework.throttling.ScopedRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"user": env("API_RATE_USER", default="1200/min"), "auth": env("API_RATE_AUTH", default="10/min")},
    "DATETIME_FORMAT": "iso-8601",
    "COERCE_DECIMAL_TO_STRING": True,
}
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env.int("JWT_ACCESS_MINUTES", default=15)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env.int("JWT_REFRESH_DAYS", default=14)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": False,
    "SIGNING_KEY": env("JWT_SIGNING_KEY", default=SECRET_KEY),
    "ALGORITHM": "HS256",
    "AUTH_HEADER_TYPES": ("Bearer",),
}
SPECTACULAR_SETTINGS = {
    "TITLE": "SparkVy API",
    "DESCRIPTION": "Staff API used by the SparkVy desktop app. Every call needs a Bearer access token from /api/v1/auth/.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SCHEMA_PATH_PREFIX": r"/api/v1",
    "ENUM_NAME_OVERRIDES": {
        "TestStatusEnum": "apps.lab.models.TestJob.Status",
        "RequestStatusEnum": "apps.intake.models.SampleRequest.Status",
        "ApplicantCategoryEnum": [("", ""), ("academy", "Academy"), ("industry", "Industry")],
    },
}
API_OTP_CHALLENGE_SECONDS = 300

# Sign-in PIN: days a computer stays on PIN before password + authenticator are needed again
PIN_DEVICE_DAYS = env.int("PIN_DEVICE_DAYS", default=14)
