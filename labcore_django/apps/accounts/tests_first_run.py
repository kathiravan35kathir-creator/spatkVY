"""First-run setup of the installed copy (desktop settings)."""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core.models import CompanyProfile
from apps.core.testing import make_staff

from . import first_run
from .roles import LAB_STAFF, OWNER



def with_first_run_mw():
    from django.conf import settings
    mw = list(settings.MIDDLEWARE)
    mw.insert(mw.index("apps.accounts.middleware.LoginRequiredMiddleware"), "apps.accounts.middleware.FirstRunMiddleware")
    return override_settings(FIRST_RUN_SETUP=True, MIDDLEWARE=mw)


GOOD = {"lab_name": "Kovai Testing Lab", "full_name": "Priya Raman", "username": "priya", "email": "",
        "password1": "Lab-Owner-2026-sun", "password2": "Lab-Owner-2026-sun"}


class FirstRunTests(TestCase):
    def setUp(self):
        first_run._done = False
        self.addCleanup(setattr, first_run, "_done", False)

    def test_everything_leads_to_setup_until_owner_exists(self):
        with with_first_run_mw():
            self.assertRedirects(self.client.get("/"), reverse("accounts:setup"), fetch_redirect_response=False)
            self.assertRedirects(self.client.get(reverse("accounts:login")), reverse("accounts:setup"), fetch_redirect_response=False)
            response = self.client.post(reverse("accounts:setup"), GOOD)
            self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
            user = get_user_model().objects.get(username="priya")
            self.assertTrue(user.groups.filter(name=OWNER).exists())
            self.assertFalse(user.is_superuser)
            self.assertEqual(CompanyProfile.get().legal_name, "Kovai Testing Lab")
            self.assertEqual(self.client.get(reverse("accounts:setup")).status_code, 404)  # closed for good
            self.assertEqual(self.client.get(reverse("accounts:login")).status_code, 200)

    def test_only_from_this_pc(self):
        with with_first_run_mw():
            response = self.client.post(reverse("accounts:setup"), GOOD, REMOTE_ADDR="192.168.1.20")
            self.assertEqual(response.status_code, 403)
            self.assertFalse(get_user_model().objects.exists())

    def test_closed_when_an_owner_exists_or_setting_off(self):
        self.assertEqual(self.client.get(reverse("accounts:setup")).status_code, 404)  # normal sites: never
        make_staff(LAB_STAFF, "lab")
        with with_first_run_mw():
            self.assertEqual(self.client.get(reverse("accounts:setup")).status_code, 200)  # a tester is not an owner
            make_staff(OWNER, "boss")
            self.assertEqual(self.client.get(reverse("accounts:setup")).status_code, 404)

    def test_weak_or_mismatched_password_refused(self):
        with with_first_run_mw():
            r = self.client.post(reverse("accounts:setup"), {**GOOD, "password2": "different-one-2026"})
            self.assertContains(r, "The two passwords are different")
            r = self.client.post(reverse("accounts:setup"), {**GOOD, "password1": "123", "password2": "123"})
            self.assertEqual(r.status_code, 200)
            self.assertFalse(get_user_model().objects.exists())
