"""Local customer portal: python manage.py runserver 8001 --settings=config.settings.portal_development"""
from .portal import *  # noqa: F401,F403

DEBUG = True
NOTIFY_SIMULATE = True  # development: pretend-send, nothing leaves the PC
