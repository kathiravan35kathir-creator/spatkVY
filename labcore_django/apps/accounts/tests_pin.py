"""Sign-in PIN on the web and the desktop API, and the live sample feed."""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts import pin
from apps.accounts.models import TrustedDevice
from apps.accounts.roles import LAB_STAFF, OWNER
from apps.core.testing import login_verified, make_staff

GOOD = "4826"


class PinRulesTests(TestCase):
    def test_pin_format_and_weak_pins(self):
        for bad in ("123", "1234567", "12a4", "1111", "1234", "9876", "000000", "345678"):
            with self.assertRaises(ValidationError, msg=bad):
                pin.validate_pin(bad)
        for good in ("4826", "50913", "207519"):
            self.assertEqual(pin.validate_pin(good), good)

    def test_credential_needs_the_secret_and_an_active_device(self):
        user = make_staff(LAB_STAFF, "ravi")
        device, credential = pin.create(user, "desktop", GOOD)
        self.assertEqual(pin.find(credential), device)
        self.assertIsNone(pin.find(credential + "x"))
        self.assertIsNone(pin.find(f"{device.pk}.wrong"))
        self.assertIsNone(pin.find(credential, "web"))
        TrustedDevice.objects.filter(pk=device.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertIsNone(pin.find(credential))
        stored = TrustedDevice.objects.get(pk=device.pk)
        self.assertNotIn(GOOD, stored.pin_hash)  # hashed like a password, never stored as typed
        self.assertNotIn(credential.split(".")[1], stored.secret_hash)


class WebPinTests(TestCase):
    def setUp(self):
        self.user = make_staff(LAB_STAFF, "asha")

    def test_offered_after_code_then_pin_signs_in(self):
        login_verified(self.client, self.user)
        response = self.client.post(reverse("accounts:pin_setup"), {"pin1": GOOD, "pin2": GOOD, "next": "/"})
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        credential = response.cookies[pin.COOKIE]
        self.assertTrue(credential["httponly"])
        self.client.logout()
        self.client.cookies[pin.COOKIE] = credential.value
        page = self.client.get(reverse("accounts:login"))
        self.assertContains(page, "Enter your PIN")
        self.assertContains(self.client.get(reverse("accounts:login") + "?password=1"), "Staff sign in")
        response = self.client.post(reverse("accounts:pin_login"), {"pin": GOOD})
        self.assertRedirects(response, reverse("core:dashboard"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 200)  # fully signed in, authenticator satisfied

    def test_five_wrong_pins_end_pin_sign_in(self):
        _device, credential = pin.create(self.user, "web", GOOD)
        self.client.cookies[pin.COOKIE] = credential
        for left in (4, 3, 2, 1):
            self.assertContains(self.client.post(reverse("accounts:pin_login"), {"pin": "9031"}), f"{left} tr")
        response = self.client.post(reverse("accounts:pin_login"), {"pin": "9031"})
        self.assertIn("password=1", response.url)
        self.assertIsNone(pin.find(credential))
        self.client.cookies[pin.COOKIE] = credential
        self.client.post(reverse("accounts:pin_login"), {"pin": GOOD})
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 302)  # right PIN no longer works

    def test_password_change_and_owner_removal_end_devices(self):
        self.user.set_password("Old-Pass-7788-x")
        self.user.save()
        login_verified(self.client, self.user)
        _d, credential = pin.create(self.user, "web", GOOD)
        self.client.post(reverse("accounts:password_change"),
                         {"old_password": "Old-Pass-7788-x", "new_password1": "New-River-4411-y", "new_password2": "New-River-4411-y"})
        self.assertIsNone(pin.find(credential))
        device, credential = pin.create(self.user, "desktop", GOOD)
        owner = make_staff(OWNER, "boss")
        login_verified(self.client, owner)
        self.client.post(reverse("accounts:user_device_remove", args=[self.user.pk, device.pk]))
        self.assertIsNone(pin.find(credential))

    def test_device_list_and_remove_own(self):
        login_verified(self.client, self.user)
        device, _c = pin.create(self.user, "desktop", GOOD)
        other = make_staff(LAB_STAFF, "other")
        theirs, their_credential = pin.create(other, "desktop", GOOD)
        self.assertContains(self.client.get(reverse("accounts:devices")), "Desktop app")
        self.assertEqual(self.client.post(reverse("accounts:devices"), {"device": theirs.pk}).status_code, 404)
        self.assertIsNotNone(pin.find(their_credential))
        self.client.post(reverse("accounts:devices"), {"device": device.pk})
        device.refresh_from_db()
        self.assertFalse(device.is_active)

    def test_inactive_user_cannot_use_pin(self):
        _d, credential = pin.create(self.user, "web", GOOD)
        self.user.is_active = False
        self.user.save()
        self.assertIsNone(pin.find(credential))


class DesktopPinTests(TestCase):
    def setUp(self):
        self.user = make_staff(LAB_STAFF, "kumar")
        self.api = APIClient()

    def test_setup_needs_full_sign_in_then_pin_returns_tokens(self):
        self.assertEqual(self.api.post("/api/v1/auth/pin/setup/", {"pin": GOOD}, format="json").status_code, 401)
        from apps.api.auth import issue_tokens
        self.api.credentials(HTTP_AUTHORIZATION="Bearer " + issue_tokens(self.user, otp=True)["access"])
        self.assertEqual(self.api.post("/api/v1/auth/pin/setup/", {"pin": "1111"}, format="json").status_code, 400)
        response = self.api.post("/api/v1/auth/pin/setup/", {"pin": GOOD, "label": "LAB-PC-2"}, format="json")
        self.assertEqual(response.status_code, 201)
        credential = response.json()["device"]
        anon = APIClient()
        wrong = anon.post("/api/v1/auth/pin/login/", {"device": credential, "pin": "9031"}, format="json")
        self.assertEqual((wrong.status_code, wrong.json()["code"]), (401, "pin_wrong"))
        ok = anon.post("/api/v1/auth/pin/login/", {"device": credential, "pin": GOOD}, format="json")
        self.assertEqual(ok.status_code, 200)
        anon.credentials(HTTP_AUTHORIZATION="Bearer " + ok.json()["access"])
        self.assertEqual(anon.get("/api/v1/me/").status_code, 200)  # PIN tokens pass the authenticator check
        APIClient().post("/api/v1/auth/pin/forget/", {"device": credential}, format="json")
        gone = APIClient().post("/api/v1/auth/pin/login/", {"device": credential, "pin": GOOD}, format="json")
        self.assertEqual((gone.status_code, gone.json()["code"]), (401, "pin_device_invalid"))

    def test_token_without_authenticator_cannot_set_pin(self):
        from apps.api.auth import issue_tokens
        self.api.credentials(HTTP_AUTHORIZATION="Bearer " + issue_tokens(self.user, otp=False)["access"])
        self.assertEqual(self.api.post("/api/v1/auth/pin/setup/", {"pin": GOOD}, format="json").status_code, 401)


class LiveFeedTests(TestCase):
    def test_dashboard_and_api_show_samples_with_stage(self):
        from apps.lab import services
        from apps.lab.tests import make_job
        owner = make_staff(OWNER, "boss")
        job = make_job(owner)
        services.change_status(job, "in_testing", owner)
        login_verified(self.client, owner)
        page = self.client.get(reverse("core:dashboard_live"))
        self.assertContains(page, "Live sample tracker")
        self.assertContains(page, job.sample.sample_code)
        self.assertContains(page, "Pending → In Progress")
        api = APIClient()
        api.force_authenticate(owner)
        data = api.get("/api/v1/dashboard/live/").json()
        row = next(r for r in data["samples"] if r["sample_code"] == job.sample.sample_code)
        self.assertEqual((row["stage_index"], row["stage"]), (2, "Testing"))
        self.assertEqual(row["tests"][0]["status"], "in_testing")
        self.assertTrue(any(e["status"] == "received" for e in data["events"]))

    def test_stage_rules(self):
        from types import SimpleNamespace as NS
        from apps.lab.queries import sample_stage
        received, waiting = NS(received_at=timezone.now()), NS(received_at=None)
        j = lambda *statuses: [NS(status=s) for s in statuses]
        self.assertEqual(sample_stage(waiting, j("pending"))[1], "Awaiting sample")
        self.assertEqual(sample_stage(received, j("pending"))[1], "Received")
        self.assertEqual(sample_stage(received, j("pending", "completed"))[1], "Testing")
        self.assertEqual(sample_stage(received, j("completed", "report_uploaded"))[1], "Report due")
        self.assertEqual(sample_stage(received, j("report_uploaded", "cancelled"))[1], "Report ready")
        self.assertEqual(sample_stage(received, j("on_hold"))[1], "On hold")
