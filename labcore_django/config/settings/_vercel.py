"""Shared by the two Vercel services (vercel.py staff, portal_vercel.py portal).

Vercel functions have a read-only disk, no background worker and no Chromium, so:
- uploaded files go to S3-compatible storage (S3_BUCKET etc. in the project's environment variables);
- Celery tasks run inline (there is no worker process to pick them up);
- the database is a cloud Postgres reached through DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD.

Importing these settings never fails, because Vercel's build reads them before any variable may be set.
The entrypoints call require_runtime_env() so a live site never starts half-configured.
"""
import os

from django.core.exceptions import ImproperlyConfigured

from .common import PRIVATE_STORAGE, S3_BUCKET

REQUIRED = ["SECRET_KEY", "DB_NAME", "DB_USER", "DB_PASSWORD", "DB_HOST", "ALLOWED_HOSTS", "ADMIN_BASE_URL", "PORTAL_BASE_URL",
            "S3_BUCKET", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"]


def storages(static_backend):
    if not S3_BUCKET:  # build time only: require_runtime_env() stops a live site without S3
        return {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}, "private": PRIVATE_STORAGE, "staticfiles": static_backend}
    public = {**PRIVATE_STORAGE, "OPTIONS": {**PRIVATE_STORAGE["OPTIONS"], "location": "media"}}
    return {"default": public, "private": PRIVATE_STORAGE, "staticfiles": static_backend}


def require_runtime_env():
    missing = [name for name in REQUIRED if not os.environ.get(name)]
    if missing:
        raise ImproperlyConfigured("Set these in Vercel (Settings > Environment Variables), then redeploy: " + ", ".join(missing))


CELERY_TASK_ALWAYS_EAGER = True


def checked(wsgi_app):
    """Wrap the WSGI app so the first request (not the build) checks the environment variables."""
    state = {"ok": False}

    def application(environ, start_response):
        if not state["ok"]:
            require_runtime_env()
            state["ok"] = True
        return wsgi_app(environ, start_response)
    return application
