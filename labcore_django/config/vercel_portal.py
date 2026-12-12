"""Vercel entrypoint for the portal service. Forces its own settings: both services share this folder and its
manage.py, so the settings cannot come from the project-wide DJANGO_SETTINGS_MODULE."""
import os

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.portal_vercel"

from django.core.wsgi import get_wsgi_application  # noqa: E402

from config.settings._vercel import checked  # noqa: E402

application = checked(get_wsgi_application())
app = application
