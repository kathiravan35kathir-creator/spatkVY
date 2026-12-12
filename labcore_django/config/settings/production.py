"""Production admin site (admin.<domain>)."""
from .admin import *  # noqa: F401,F403
from .admin import STORAGES
from ._hardening import *  # noqa: F401,F403
from ._hardening import STORAGES_STATIC

STORAGES = {**STORAGES, "staticfiles": STORAGES_STATIC}
