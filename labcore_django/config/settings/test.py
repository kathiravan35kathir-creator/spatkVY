"""Test settings: admin site config on PostgreSQL (RLS tests need it), fast hashing, no network."""
from .admin import *  # noqa: F401,F403

DEBUG = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # speed only; prod uses Argon2
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CELERY_TASK_ALWAYS_EAGER = True
CELERY_BROKER_URL = "memory://"
WHATSAPP_PROVIDER = SMS_PROVIDER = EMAIL_PROVIDER = "console"
NOTIFY_SIMULATE = True
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "private": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
LOGGING = {"version": 1, "disable_existing_loggers": False, "handlers": {"null": {"class": "logging.NullHandler"}},
           "root": {"handlers": ["null"]}, "loggers": {"django.request": {"handlers": ["null"], "propagate": False}}}
