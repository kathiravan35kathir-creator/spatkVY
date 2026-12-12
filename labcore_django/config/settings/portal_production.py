"""Production customer portal (portal.<domain>)."""
from .portal import *  # noqa: F401,F403
from .portal import STORAGES
from ._hardening import *  # noqa: F401,F403
from ._hardening import STORAGES_STATIC

STORAGES = {**STORAGES, "staticfiles": STORAGES_STATIC}
