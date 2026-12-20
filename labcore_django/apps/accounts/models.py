"""Roles: every role is a Django Group; RoleProfile marks the three system roles and holds a description."""
from django.contrib.auth.models import Group
import uuid

from django.db import models


class RoleProfile(models.Model):
    group = models.OneToOneField(Group, on_delete=models.CASCADE, related_name="role_profile")
    description = models.CharField(max_length=200, blank=True)
    is_system = models.BooleanField(default=False, help_text="Owner, Accounts and Lab Staff are kept in code and cannot be edited")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_system", "group__name"]

    def __str__(self):
        return self.group.name


def role_groups():
    """Groups that are roles (system or custom), system first."""
    return Group.objects.filter(role_profile__isnull=False).order_by("-role_profile__is_system", "name")


class StaffProfile(models.Model):
    """Per-user account state. `must_change_password` is set whenever someone else chooses the password
    (a new account, or the Owner resetting it), so only the person themself knows their working password."""
    user = models.OneToOneField("auth.User", on_delete=models.CASCADE, related_name="staff_profile")
    must_change_password = models.BooleanField(default=False)
    password_changed_at = models.DateTimeField(null=True, blank=True)

    class TextSize(models.TextChoices):
        SMALL = "small", "Small"
        NORMAL = "normal", "Normal"
        LARGE = "large", "Large"
        XLARGE = "xlarge", "Extra large"

    text_size = models.CharField("Screen and text size", max_length=8, choices=TextSize.choices, default=TextSize.NORMAL,
                                 help_text="Each person picks their own; it changes only their screen")

    class Theme(models.TextChoices):
        LIGHT = "light", "Light"
        DARK = "dark", "Dark"
        SYSTEM = "system", "Same as this computer"

    theme = models.CharField("Colours", max_length=8, choices=Theme.choices, default=Theme.LIGHT,
                             help_text="Light or dark screens; each person picks their own")

    def __str__(self):
        return f"{self.user.username} profile"


def display_of(user) -> tuple[str, str]:
    """(text size, theme) for this person, in one query."""
    if not getattr(user, "is_authenticated", False):
        return StaffProfile.TextSize.NORMAL, StaffProfile.Theme.LIGHT
    row = StaffProfile.objects.filter(user=user).values_list("text_size", "theme").first()
    return (row[0] or StaffProfile.TextSize.NORMAL, row[1] or StaffProfile.Theme.LIGHT) if row else (StaffProfile.TextSize.NORMAL, StaffProfile.Theme.LIGHT)


def text_size_of(user) -> str:
    if not getattr(user, "is_authenticated", False):
        return StaffProfile.TextSize.NORMAL
    return StaffProfile.objects.filter(user=user).values_list("text_size", flat=True).first() or StaffProfile.TextSize.NORMAL


def must_change_password(user) -> bool:
    if not getattr(user, "is_authenticated", False):
        return False
    return StaffProfile.objects.filter(user=user, must_change_password=True).exists()


def set_must_change_password(user, value: bool):
    from django.utils import timezone
    profile, _ = StaffProfile.objects.get_or_create(user=user)
    profile.must_change_password = value
    if not value:
        profile.password_changed_at = timezone.now()
    profile.save()


class TrustedDevice(models.Model):
    """A computer or browser where the user signed in fully (password + authenticator) and set a sign-in PIN.
    The device keeps a random secret (cookie or desktop store); the server keeps only its hash and the PIN's hash.
    Ends when it expires (PIN_DEVICE_DAYS), after too many wrong PINs, on a password change, or when removed."""
    class Kind(models.TextChoices):
        WEB = "web", "Web browser"
        DESKTOP = "desktop", "Desktop app"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="trusted_devices")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    label = models.CharField(max_length=120, blank=True)
    secret_hash = models.CharField(max_length=64, unique=True, editable=False)
    pin_hash = models.CharField(max_length=128, editable=False)
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoke_reason = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.username}: {self.get_kind_display()} {self.label}"

    @property
    def is_active(self):
        from django.utils import timezone
        return self.revoked_at is None and self.expires_at > timezone.now()
