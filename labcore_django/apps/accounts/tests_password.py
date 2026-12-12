"""Own password change, and the forced change after someone else chose the password."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import must_change_password, set_must_change_password
from apps.accounts.roles import LAB_STAFF, OWNER
from apps.core.testing import login_verified, make_staff

User = get_user_model()
NEW = "Wide-River-Lamp-2026"


class PasswordChangeTests(TestCase):
    def setUp(self):
        self.owner = make_staff(OWNER, "boss")
        login_verified(self.client, self.owner)

    def test_owner_created_account_must_change_password_first(self):
        response = self.client.post(reverse("accounts:user_add"), {
            "username": "asha", "first_name": "Asha", "last_name": "", "email": "asha@example.com", "is_active": "on",
            "role": LAB_STAFF, "password1": "Temp-Pass-4821-xyz", "password2": "Temp-Pass-4821-xyz"})
        self.assertRedirects(response, reverse("accounts:users"))
        asha = User.objects.get(username="asha")
        self.assertTrue(must_change_password(asha))

        staff_client = self.client_class()
        login_verified(staff_client, asha)
        self.assertRedirects(staff_client.get(reverse("core:dashboard")), reverse("accounts:password_change"), fetch_redirect_response=False)
        self.assertContains(staff_client.get(reverse("accounts:password_change")), "Choose your own password")

        response = staff_client.post(reverse("accounts:password_change"),
                                     {"old_password": "Temp-Pass-4821-xyz", "new_password1": NEW, "new_password2": NEW})
        self.assertRedirects(response, reverse("core:dashboard"), fetch_redirect_response=False)
        asha.refresh_from_db()
        self.assertTrue(asha.check_password(NEW))
        self.assertFalse(must_change_password(asha))
        self.assertEqual(staff_client.get(reverse("core:dashboard")).status_code, 200)  # still signed in

    def test_wrong_current_password_or_weak_new_password_refused(self):
        self.owner.set_password("Current-Pass-7788")
        self.owner.save()
        login_verified(self.client, self.owner)
        url = reverse("accounts:password_change")
        self.assertContains(self.client.post(url, {"old_password": "nope", "new_password1": NEW, "new_password2": NEW}), "not right")
        self.assertContains(self.client.post(url, {"old_password": "Current-Pass-7788", "new_password1": "password123",
                                                   "new_password2": "password123"}), "too common")
        self.assertContains(self.client.post(url, {"old_password": "Current-Pass-7788", "new_password1": NEW,
                                                   "new_password2": NEW + "x"}), "do not match")
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password("Current-Pass-7788"))

    def test_menu_offers_change_password(self):
        self.assertContains(self.client.get(reverse("core:dashboard")), reverse("accounts:password_change"))

    def test_desktop_sign_in_refused_until_password_changed(self):
        user = make_staff(LAB_STAFF, "ravi")
        user.set_password("Temp-Pass-4821-xyz")
        user.save()
        set_must_change_password(user, True)
        api = APIClient()
        response = api.post("/api/v1/auth/login/", {"username": "ravi", "password": "Temp-Pass-4821-xyz"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertIn("choose your own password", response.json()["detail"])
