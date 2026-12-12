"""Customer portal on Vercel (service "portal", served under /portal/ on the same domain as the staff site).

Vercel passes the full path (/portal/f/...) to the service, so the portal URLs are mounted under portal/
(config/urls_portal_vercel.py). Its cookies are limited to /portal/ and keep their own names, so the staff and
portal sessions never mix even though they share a host. Set PORTAL_BASE_URL=https://<domain>/portal.
"""
from .portal_production import *  # noqa: F401,F403
from .portal_production import STORAGES
from ._vercel import CELERY_TASK_ALWAYS_EAGER, storages  # noqa: F401

ROOT_URLCONF = "config.urls_portal_vercel"
SESSION_COOKIE_PATH = "/portal/"
CSRF_COOKIE_PATH = "/portal/"
STATIC_URL = "/static/"  # the staff service serves the same collected static files at /static/
STORAGES = storages(STORAGES["staticfiles"])
WSGI_APPLICATION = "config.vercel_portal.application"
del ASGI_APPLICATION  # noqa: F821 - Vercel prefers ASGI when it is set; serve through WSGI only
