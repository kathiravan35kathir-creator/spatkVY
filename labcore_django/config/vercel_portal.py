"""Vercel entrypoint for the customer portal (service "portal"). Forces the portal settings: the two services share
this folder and its manage.py, so the settings cannot come from the project-wide DJANGO_SETTINGS_MODULE."""
import os

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.portal_vercel"

from django.core.wsgi import get_wsgi_application  # noqa: E402

application = get_wsgi_application()
app = application
