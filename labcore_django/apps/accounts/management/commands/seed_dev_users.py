"""Create one local test user per role from .env (development only).

  DEV_OWNER_PASSWORD=...  DEV_ACCOUNTS_PASSWORD=...  DEV_LAB_PASSWORD=...
  python manage.py seed_dev_users

Usernames: owner, accounts, labstaff. Refuses to run when DEBUG is off.
"""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.roles import ACCOUNTS, LAB_STAFF, OWNER, sync_roles

USERS = [("owner", OWNER, "DEV_OWNER_PASSWORD"), ("accounts", ACCOUNTS, "DEV_ACCOUNTS_PASSWORD"), ("labstaff", LAB_STAFF, "DEV_LAB_PASSWORD")]


class Command(BaseCommand):
    help = "Create local test users for each role (DEBUG only)."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_dev_users only runs with DEBUG=True.")
        import environ
        env = environ.Env()
        sync_roles()
        User = get_user_model()
        for username, role, key in USERS:
            password = env(key, default="")
            if not password:
                self.stdout.write(f"Skipped {username}: {key} not set in .env")
                continue
            user, created = User.objects.get_or_create(username=username, defaults={"email": f"{username}@localhost", "first_name": role})
            user.set_password(password)
            user.save()
            user.groups.set([Group.objects.get(name=role)])
            self.stdout.write(f"{'Created' if created else 'Updated'} {username} ({role})")
