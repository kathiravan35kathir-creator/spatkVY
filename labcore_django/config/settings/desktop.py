"""Installed copy (the SparkVy.exe package): the whole system on one PC, with its own database.

SparkVy.exe starts this through packaging/sparkvy_service.py, which first loads data/.env (made on
the first run with fresh random keys) and sets SPARKVY_DATA to the package's data folder. Everything
the system writes (database, uploads, logs) lives in that folder, so unzipping a newer version over
the old one never touches the data.

Same as the office-network setup (lan.py), plus:
- the first-run setup page (lab name and owner login), open only from this PC and only until an
  owner exists;
- this PC's addresses are allowed automatically, so staff PCs can open http://<this PC>:<port>/.
"""
import os
from pathlib import Path

from .lan import *  # noqa: F401,F403
from .lan import ALLOWED_HOSTS, MIDDLEWARE, env

DATA_DIR = Path(os.environ.get("SPARKVY_DATA", BASE_DIR / "data"))  # noqa: F405

MEDIA_ROOT = DATA_DIR / "media"  # private uploads: PRIVATE_MEDIA_ROOT, set to data/private_media by the service

FIRST_RUN_SETUP = True
_mw = list(MIDDLEWARE)
_mw.insert(_mw.index("apps.accounts.middleware.LoginRequiredMiddleware"), "apps.accounts.middleware.FirstRunMiddleware")
MIDDLEWARE = _mw

ALLOWED_HOSTS = [*ALLOWED_HOSTS, *[h for h in os.environ.get("SPARKVY_HOSTS", "").split(",") if h]]

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"file": {"class": "logging.handlers.RotatingFileHandler", "filename": str(DATA_DIR / "logs" / "server.log"),
                          "maxBytes": 5 * 1024 * 1024, "backupCount": 3, "encoding": "utf-8", "formatter": "plain", "delay": True}},
    "root": {"handlers": ["file"], "level": env("LOG_LEVEL", default="INFO")},
    "loggers": {"axes": {"level": "WARNING"}},
}
