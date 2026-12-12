"""Test helpers: staff users per role, and login that also satisfies the OTP requirement."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.roles import sync_roles


def make_staff(role: str, username: str | None = None, **extra):
    sync_roles()
    user = get_user_model().objects.create_user(username or role.lower().replace(" ", "_"), f"{username or 'u'}@example.com", "Str0ng-pass-word!", **extra)
    user.groups.add(Group.objects.get(name=role))
    return user


def login_verified(client, user):
    """force_login plus a confirmed authenticator device marked as verified in the session."""
    client.force_login(user)
    device = TOTPDevice.objects.filter(user=user, confirmed=True).first() or TOTPDevice.objects.create(user=user, name="test", confirmed=True)
    session = client.session
    session[DEVICE_ID_SESSION_KEY] = device.persistent_id
    session.save()
    return device
