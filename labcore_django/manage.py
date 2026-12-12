#!/usr/bin/env python
import os
import sys

if __name__ == "__main__":
    default = "config.settings.test" if len(sys.argv) > 1 and sys.argv[1] == "test" else "config.settings.development"
    if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV") or os.path.abspath(__file__).startswith("/vercel/"):  # Vercel build and functions
        default = "config.settings.vercel"
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", default)
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)
