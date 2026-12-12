"""Staff site on Vercel (service "staff", served at /). Production settings plus the Vercel limits in _vercel.py."""
from .production import *  # noqa: F401,F403
from .production import STORAGES
from ._vercel import CELERY_TASK_ALWAYS_EAGER, storages  # noqa: F401

STORAGES = storages(STORAGES["staticfiles"])
WSGI_APPLICATION = "config.vercel_staff.application"
del ASGI_APPLICATION  # noqa: F821 - Vercel prefers ASGI when it is set; serve through WSGI only
