"""Sign-in PIN: after one full sign-in (password + authenticator) a computer or browser can be opened with a
4–6 digit PIN until the device expires. The PIN alone is useless elsewhere: it only works together with the
random device secret that never leaves that computer (an HttpOnly cookie, or the desktop app's protected store)."""
import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import TrustedDevice

MAX_PIN_FAILURES = 5
COOKIE = "svy_device"
SKIP_COOKIE = "svy_pin_skip"


def device_days() -> int:
    return getattr(settings, "PIN_DEVICE_DAYS", 14)


def validate_pin(pin: str) -> str:
    pin = (pin or "").strip()
    if not re.fullmatch(r"\d{4,6}", pin):
        raise ValidationError("Use 4 to 6 digits.")
    digits = [int(c) for c in pin]
    steps = {b - a for a, b in zip(digits, digits[1:])}
    if len(set(digits)) == 1 or steps in ({1}, {-1}):
        raise ValidationError("Too easy to guess. Avoid repeated digits like 1111 and runs like 1234.")
    return pin


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def create(user, kind: str, pin: str, label: str = "") -> tuple[TrustedDevice, str]:
    """New trusted device; returns it and the credential to give to the computer (shown nowhere else)."""
    pin = validate_pin(pin)
    secret = secrets.token_urlsafe(32)
    device = TrustedDevice.objects.create(
        user=user, kind=kind, label=label[:120], secret_hash=_hash(secret), pin_hash=make_password(pin),
        expires_at=timezone.now() + timedelta(days=device_days()))
    return device, f"{device.pk}.{secret}"


def find(credential: str, kind: str | None = None):
    """The active device this credential belongs to, or None. Constant-time secret comparison."""
    if not credential or "." not in credential:
        return None
    device_id, secret = credential.split(".", 1)
    try:
        device = TrustedDevice.objects.select_related("user").get(pk=device_id)
    except (TrustedDevice.DoesNotExist, ValueError, ValidationError):
        return None
    if not hmac.compare_digest(device.secret_hash, _hash(secret)):
        return None
    if not device.is_active or not device.user.is_active or (kind and device.kind != kind):
        return None
    return device


def check(device: TrustedDevice, pin: str) -> tuple[bool, int]:
    """Verify the PIN. Returns (ok, attempts_left). Too many failures end the device."""
    with transaction.atomic():
        device = TrustedDevice.objects.select_for_update().get(pk=device.pk)
        if not device.is_active:
            return False, 0
        if check_password((pin or "").strip(), device.pin_hash):
            device.failed_attempts, device.last_used_at = 0, timezone.now()
            device.save(update_fields=["failed_attempts", "last_used_at"])
            return True, MAX_PIN_FAILURES
        device.failed_attempts += 1
        if device.failed_attempts >= MAX_PIN_FAILURES:
            device.revoked_at, device.revoke_reason = timezone.now(), "Too many wrong PINs"
        device.save(update_fields=["failed_attempts", "revoked_at", "revoke_reason"])
        return False, max(0, MAX_PIN_FAILURES - device.failed_attempts)


def revoke(device: TrustedDevice, reason: str):
    if device.revoked_at is None:
        device.revoked_at, device.revoke_reason = timezone.now(), reason[:120]
        device.save(update_fields=["revoked_at", "revoke_reason"])


def revoke_all(user, reason: str) -> int:
    return TrustedDevice.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=timezone.now(), revoke_reason=reason[:120])


def set_cookie(response, credential: str):
    response.set_cookie(COOKIE, credential, max_age=device_days() * 86400, httponly=True, samesite="Lax",
                        secure=settings.SESSION_COOKIE_SECURE)


def web_device(request):
    return find(request.COOKIES.get(COOKIE, ""), TrustedDevice.Kind.WEB)


def verified_totp_device(user):
    """The authenticator device to mark the session verified with after a correct PIN."""
    from django_otp.plugins.otp_totp.models import TOTPDevice
    return TOTPDevice.objects.filter(user=user, confirmed=True).first()
