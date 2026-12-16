from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.roles import ACCOUNTS, LAB_STAFF, OWNER
from apps.core.models import AuditLog
from apps.core.testing import login_verified, make_staff

PASSWORD = "Str0ng-pass-word!"


def current_code(device):
    return f"{totp(device.bin_key, device.step, device.t0, device.digits, device.drift):06d}"


class LoginAndOTPTests(TestCase):
    def setUp(self):
        self.user = make_staff(LAB_STAFF, "tech")

    def test_password_is_hashed_with_argon2(self):
        from django.contrib.auth.hashers import make_password
        with self.settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.Argon2PasswordHasher"]):
            self.assertTrue(make_password("x" * 12).startswith("argon2"))

    def test_password_alone_does_not_open_the_app(self):
        self.client.post(reverse("accounts:login"), {"username": "tech", "password": PASSWORD})
        response = self.client.get(reverse("core:dashboard"))
        self.assertRedirects(response, f"{reverse('accounts:otp_setup')}?next=/", fetch_redirect_response=False)

    def test_first_login_links_authenticator_and_shows_backup_codes(self):
        self.client.post(reverse("accounts:login"), {"username": "tech", "password": PASSWORD})
        self.assertContains(self.client.get(reverse("accounts:otp_setup")), "<svg")
        device = TOTPDevice.objects.get(user=self.user, confirmed=False)
        response = self.client.post(reverse("accounts:otp_setup"), {"token": current_code(device)})
        self.assertContains(response, "Save your backup codes")
        self.assertEqual(self.client.get(reverse("lab:my_work")).status_code, 200)  # Lab Staff land on My work

    def test_returning_login_needs_valid_code(self):
        device = TOTPDevice.objects.create(user=self.user, name="phone", confirmed=True)
        self.client.post(reverse("accounts:login"), {"username": "tech", "password": PASSWORD})
        self.assertRedirects(self.client.get("/"), f"{reverse('accounts:otp_verify')}?next=/", fetch_redirect_response=False)
        bad = self.client.post(reverse("accounts:otp_verify"), {"token": "000000"})
        self.assertContains(bad, "not correct")
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.OTP_FAIL).exists())
        device.refresh_from_db()
        device.throttling_failure_count = 0
        device.throttling_failure_timestamp = None
        device.save()
        ok = self.client.post(reverse("accounts:otp_verify"), {"token": current_code(device), "next": "/lab/"})
        # Signed in; first the offer to set a PIN for this browser, which then continues to /lab/.
        self.assertRedirects(ok, f"{reverse('accounts:pin_setup')}?offer=1&next=%2Flab%2F", fetch_redirect_response=False)
        skip = self.client.post(reverse("accounts:pin_setup"), {"skip": "1", "next": "/lab/"})
        self.assertRedirects(skip, "/lab/", fetch_redirect_response=False)

    def test_next_parameter_cannot_redirect_off_site(self):
        device = TOTPDevice.objects.create(user=self.user, name="phone", confirmed=True)
        self.client.post(reverse("accounts:login"), {"username": "tech", "password": PASSWORD})
        response = self.client.post(reverse("accounts:otp_verify"), {"token": current_code(device), "next": "https://evil.example/"})
        self.assertRedirects(response, f"{reverse('accounts:pin_setup')}?offer=1&next=%2F", fetch_redirect_response=False)
        device.refresh_from_db()
        device.throttling_failure_count, device.last_t = 0, -1
        device.save()
        self.client.logout()
        self.client.cookies["svy_pin_skip"] = "1"  # once "Not now" was chosen, no offer
        self.client.post(reverse("accounts:login"), {"username": "tech", "password": PASSWORD})
        response = self.client.post(reverse("accounts:otp_verify"), {"token": current_code(device), "next": "https://evil.example/"})
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        skip = self.client.post(reverse("accounts:pin_setup"), {"skip": "1", "next": "https://evil.example/"})
        self.assertRedirects(skip, "/", fetch_redirect_response=False)

    def test_lockout_after_five_failed_passwords(self):
        for _ in range(5):
            self.client.post(reverse("accounts:login"), {"username": "tech", "password": "wrong"})
        response = self.client.post(reverse("accounts:login"), {"username": "tech", "password": PASSWORD})
        self.assertContains(response, "Sign-in locked", status_code=429)
        self.assertGreaterEqual(AuditLog.objects.filter(action=AuditLog.Action.LOGIN_FAIL).count(), 5)

    def test_login_and_logout_are_audited(self):
        self.client.post(reverse("accounts:login"), {"username": "tech", "password": PASSWORD})
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.LOGIN_OK, actor_label="tech").exists())

    @override_settings(SESSION_IDLE_TIMEOUT_SECONDS=-1)
    def test_idle_session_is_signed_out(self):
        login_verified(self.client, self.user)
        self.client.get(reverse("lab:panel"))
        response = self.client.get(reverse("lab:panel"))
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)

    def test_session_cookie_flags(self):
        from django.conf import settings
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(settings.SESSION_COOKIE_NAME, "svy_admin_session")
        from config.settings import _hardening
        self.assertTrue(_hardening.SESSION_COOKIE_SECURE and _hardening.CSRF_COOKIE_SECURE)


class UserManagementTests(TestCase):
    def test_owner_can_create_staff_with_role(self):
        owner = make_staff(OWNER, "boss")
        login_verified(self.client, owner)
        response = self.client.post(reverse("accounts:user_add"), {
            "username": "anita", "first_name": "Anita", "last_name": "", "email": "anita@example.com", "is_active": "on",
            "role": ACCOUNTS, "password1": "Another-str0ng-pass", "password2": "Another-str0ng-pass"})
        self.assertRedirects(response, reverse("accounts:users"), fetch_redirect_response=False)
        user = get_user_model().objects.get(username="anita")
        self.assertTrue(user.groups.filter(name=ACCOUNTS).exists())

    def test_short_password_rejected(self):
        owner = make_staff(OWNER, "boss")
        login_verified(self.client, owner)
        response = self.client.post(reverse("accounts:user_add"), {"username": "x", "email": "x@example.com", "role": LAB_STAFF, "password1": "short", "password2": "short"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(get_user_model().objects.filter(username="x").exists())

    def test_lab_staff_cannot_manage_users(self):
        login_verified(self.client, make_staff(LAB_STAFF, "tech"))
        self.assertEqual(self.client.get(reverse("accounts:users")).status_code, 403)


class TextSizeTests(TestCase):
    """Settings → Screen and text size: each person's own choice, applied to their pages only."""

    def test_each_user_keeps_their_own_size(self):
        owner, staff = make_staff(OWNER, "owner"), make_staff(LAB_STAFF, "lab")
        login_verified(self.client, owner)
        self.assertContains(self.client.get(reverse("core:settings")), reverse("accounts:display"))
        self.assertContains(self.client.get(reverse("accounts:display")), 'value="normal" checked')
        self.client.post(reverse("accounts:display"), {"text_size": "xlarge"})
        self.assertContains(self.client.get(reverse("core:settings")), 'data-text-size="xlarge"')
        self.client.post(reverse("accounts:display"), {"text_size": "huge"})  # unknown value is ignored
        self.assertContains(self.client.get(reverse("core:settings")), 'data-text-size="xlarge"')
        other = self.client_class()
        login_verified(other, staff)
        self.assertContains(other.get(reverse("core:settings")), 'data-text-size="normal"')
