"""Local admin site: python manage.py runserver 8000"""
from .admin import *  # noqa: F401,F403

DEBUG = True
NOTIFY_SIMULATE = True  # development: pretend-send, nothing leaves the PC
