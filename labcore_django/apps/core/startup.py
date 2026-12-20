"""Checks made when a real server starts (WSGI entry points), not when settings are merely imported.

Vercel's build imports the settings before any secret exists, so these cannot live in the settings files.
"""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

KNOWN_DEFAULT = "unsafe-local-development-key-change-me"


def check_secrets():
    """Refuse to serve with the public default SECRET_KEY: anyone could forge sessions and signed file links."""
    if settings.DEBUG:
        return
    key = settings.SECRET_KEY or ""
    if key == KNOWN_DEFAULT or len(key) < 32:
        raise ImproperlyConfigured("SECRET_KEY is missing or too short. Set a long random SECRET_KEY in .env before starting the server.")
