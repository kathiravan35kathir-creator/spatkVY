"""Vercel entrypoint for the staff site (service "staff")."""
import os

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.vercel"

from django.core.wsgi import get_wsgi_application  # noqa: E402

application = get_wsgi_application()
app = application
