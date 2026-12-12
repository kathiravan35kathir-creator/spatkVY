#!/usr/bin/env python
import os
import sys


def default_settings():
    if len(sys.argv) > 1 and sys.argv[1] == "test":
        return "config.settings.test"
    # Vercel reads the settings by running this file once per service, inside that service's own virtualenv
    # (.vercel/python/services/<name>/.venv). Each service gets its own settings and therefore its own WSGI app.
    venv = (os.environ.get("VIRTUAL_ENV", "") + "|" + sys.prefix).replace("\\", "/")
    if "/services/portal/" in venv:
        return "config.settings.portal_vercel"
    if "/.vercel/" in venv or os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"):
        return "config.settings.vercel"
    return "config.settings.development"


if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", default_settings())
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)
