"""Celery worker entry point: celery -A config worker -l info  (and `celery -A config beat`)."""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")
app = Celery("sparkvy")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
