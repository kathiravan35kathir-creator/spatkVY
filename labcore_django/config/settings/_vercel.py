"""Shared by the two Vercel services (vercel.py staff, portal_vercel.py portal).

Vercel functions have a read-only disk, no background worker and no Chromium, so:
- uploaded files must go to S3-compatible storage (S3_BUCKET etc. in the project's environment variables);
- Celery tasks run inline (there is no worker process to pick them up);
- the database is a cloud Postgres reached through DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD.
"""
from django.core.exceptions import ImproperlyConfigured

from .common import PRIVATE_STORAGE, S3_BUCKET


def storages(static_backend):
    if not S3_BUCKET:
        raise ImproperlyConfigured("On Vercel, set S3_BUCKET (and S3_ENDPOINT_URL, S3_REGION, S3_ACCESS_KEY_ID, "
                                   "S3_SECRET_ACCESS_KEY): the function disk is read-only, so uploads cannot be kept there.")
    public = {**PRIVATE_STORAGE, "OPTIONS": {**PRIVATE_STORAGE["OPTIONS"], "location": "media"}}
    return {"default": public, "private": PRIVATE_STORAGE, "staticfiles": static_backend}


CELERY_TASK_ALWAYS_EAGER = True
