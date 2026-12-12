"""Customer site (portal.<domain>): public form links and the customer portal.

Runs as its own process with its own URL config (no staff URLs exist here) and, in
production, its own database login that is a member of the RLS-restricted role `app_portal`.
"""
from .common import *  # noqa: F401,F403
from .common import DATABASES, PORTAL_MIDDLEWARE, TEMPLATES, env

ROOT_URLCONF = "config.urls_portal"
MIDDLEWARE = PORTAL_MIDDLEWARE
SESSION_COOKIE_NAME = "svy_portal_session"
CSRF_COOKIE_NAME = "svy_portal_csrf"
SITE_ROLE = "portal"
TEMPLATES[0]["OPTIONS"]["context_processors"] = [
    "django.template.context_processors.request",
    "django.contrib.messages.context_processors.messages",
    "apps.core.context_processors.shell_context",
]
if "postgresql" in DATABASES["default"]["ENGINE"]:
    DATABASES["default"]["USER"] = env("DB_PORTAL_USER", default=DATABASES["default"]["USER"])
    DATABASES["default"]["PASSWORD"] = env("DB_PORTAL_PASSWORD", default=DATABASES["default"]["PASSWORD"])
# Django admin and django-axes are installed for the shared codebase but are not routed or used
# on the portal host (see config/urls_portal.py), so their admin-host checks do not apply here.
SILENCED_SYSTEM_CHECKS = ["admin.E402", "admin.E408", "axes.W002"]
