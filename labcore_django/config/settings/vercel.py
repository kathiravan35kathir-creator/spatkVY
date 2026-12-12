"""Staff site on Vercel (service "staff", served at /). Production settings plus the Vercel limits in _vercel.py."""
from .production import *  # noqa: F401,F403
from .production import STORAGES
from ._vercel import CELERY_TASK_ALWAYS_EAGER, storages  # noqa: F401

STORAGES = storages(STORAGES["staticfiles"])
WSGI_APPLICATION = "config.vercel_staff.application"
ASGI_APPLICATION = None  # serve through WSGI only (Vercel prefers ASGI when both are set)
