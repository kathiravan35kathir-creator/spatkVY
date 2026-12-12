"""Office network: this PC (the main system) serves the web admin and the desktop API to staff PCs on the
same local network. Run it with run-office-server.ps1.

- Debug pages are off, so staff never see code or settings when something fails.
- Plain HTTP, so it is for the office network only. Anything reachable from the internet must use
  production.py behind HTTPS (PLAN.md, deploy).
- Background jobs run inline (no Celery worker to keep running on this PC).
"""
from .admin import *  # noqa: F401,F403
from .common import env

DEBUG = False
# This PC's address and name on the office network, e.g. LAN_HOSTS=192.168.1.4,Lucifer
ALLOWED_HOSTS = [*ALLOWED_HOSTS, *env.list("LAN_HOSTS", default=[])]  # noqa: F405
CELERY_TASK_ALWAYS_EAGER = env.bool("LAN_TASKS_INLINE", default=True)
