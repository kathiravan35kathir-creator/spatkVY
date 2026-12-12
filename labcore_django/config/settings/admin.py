"""Staff site (admin.<domain>): Owner, Accounts and Lab Staff."""
from .common import *  # noqa: F401,F403
from .common import ADMIN_MIDDLEWARE

ROOT_URLCONF = "config.urls_admin"
MIDDLEWARE = ADMIN_MIDDLEWARE
SESSION_COOKIE_NAME = "svy_admin_session"
CSRF_COOKIE_NAME = "svy_admin_csrf"
SITE_ROLE = "admin"
