"""Role x URL matrix: every staff screen is checked against Owner, Accounts and Lab Staff."""
from django.test import TestCase
from django.urls import reverse

from apps.accounts.roles import ACCOUNTS, LAB_STAFF, OWNER
from apps.core import factories
from apps.core.testing import login_verified, make_staff
from apps.intake import services as intake

ALLOW, DENY = 200, 403


class PermissionMatrixTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = {role: make_staff(role, role.lower().replace(" ", "")) for role in (OWNER, ACCOUNTS, LAB_STAFF)}
        cls.t = factories.test_type()
        party, contact = factories.customer()
        link, _ = intake.create_form_link(customer=party, contact=contact, test_types=[cls.t], user=cls.users[OWNER], send=False)
        cls.req = intake.submit(link, [intake.MaterialEntry("Cubes", tests=[intake.TestEntry(cls.t.latest_version(), {"grade": "M20", "cubes": "1"})])])
        cls.job = cls.req.samples.get().jobs.get()

    def matrix(self):
        return [
            (reverse("core:dashboard"), ALLOW, ALLOW, ALLOW),
            (reverse("accounts:users"), ALLOW, DENY, DENY),
            (reverse("accounts:user_add"), ALLOW, DENY, DENY),
            (reverse("core:company"), ALLOW, DENY, DENY),
            (reverse("core:audit"), ALLOW, DENY, DENY),
            (reverse("notify:index"), ALLOW, ALLOW, DENY),
            (reverse("parties:index"), ALLOW, ALLOW, ALLOW),
            (reverse("parties:add"), ALLOW, ALLOW, DENY),
            (reverse("items:index"), ALLOW, ALLOW, ALLOW),
            (reverse("items:add"), ALLOW, ALLOW, DENY),
            (reverse("forms_builder:index"), ALLOW, ALLOW, ALLOW),
            (reverse("forms_builder:add"), ALLOW, DENY, DENY),
            (reverse("intake:links"), ALLOW, ALLOW, ALLOW),
            (reverse("intake:send"), ALLOW, ALLOW, ALLOW),
            (reverse("intake:requests"), ALLOW, ALLOW, ALLOW),
            (reverse("intake:request_detail", args=[self.req.pk]), ALLOW, ALLOW, ALLOW),
            (reverse("lab:panel"), ALLOW, ALLOW, ALLOW),
            (reverse("lab:board"), ALLOW, ALLOW, ALLOW),
            (reverse("lab:job", args=[self.job.pk]), ALLOW, ALLOW, ALLOW),
            (reverse("billing:dashboard"), ALLOW, ALLOW, DENY),
            (reverse("billing:list", args=["invoices"]), ALLOW, ALLOW, DENY),
            (reverse("billing:new", args=["invoices"]), ALLOW, ALLOW, DENY),
            (reverse("billing:payments"), ALLOW, ALLOW, DENY),
            (reverse("billing:payment_new"), ALLOW, ALLOW, DENY),
            (reverse("billing:books"), ALLOW, ALLOW, DENY),
            (reverse("reports:index"), ALLOW, ALLOW, DENY),
            (reverse("reports:gstr1"), ALLOW, ALLOW, DENY),
            (reverse("reports:trial_balance"), ALLOW, ALLOW, DENY),
        ]

    def test_matrix(self):
        roles = (OWNER, ACCOUNTS, LAB_STAFF)
        for url, *expected in self.matrix():
            for role, want in zip(roles, expected):
                with self.subTest(url=url, role=role):
                    login_verified(self.client, self.users[role])
                    self.assertEqual(self.client.get(url).status_code, want)

    def test_user_without_role_sees_nothing(self):
        from django.contrib.auth import get_user_model
        nobody = get_user_model().objects.create_user("nobody", "n@example.com", "Str0ng-pass-word!")
        login_verified(self.client, nobody)
        for url, *_ in self.matrix():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_anonymous_redirected_to_login(self):
        for url, *_ in self.matrix():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 302)
