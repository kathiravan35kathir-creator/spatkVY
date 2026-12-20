"""Light/dark screens: each person's own choice, the switch in the top bar, and the generated dark styles."""
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.accounts.roles import LAB_STAFF, OWNER, RECEPTION
from apps.core.templatetags.ui import nav_section
from apps.core.testing import login_verified, make_staff


class ThemeTests(TestCase):
    def setUp(self):
        self.owner = make_staff(OWNER, "owner")
        login_verified(self.client, self.owner)

    def test_light_by_default_and_switch_returns_to_same_page(self):
        page = reverse("parties:index")
        self.assertContains(self.client.get(page), 'data-theme="light"')
        response = self.client.post(reverse("accounts:theme"), {"theme": "dark", "next": page})
        self.assertRedirects(response, page, fetch_redirect_response=False)
        self.assertContains(self.client.get(page), 'data-theme="dark"')

    def test_unknown_value_and_outside_address_are_ignored(self):
        response = self.client.post(reverse("accounts:theme"), {"theme": "purple", "next": "https://evil.example/"})
        self.assertEqual(response["Location"], "/")
        self.assertContains(self.client.get(reverse("core:settings")), 'data-theme="light"')

    def test_screen_settings_page_saves_colours_and_size_separately(self):
        self.client.post(reverse("accounts:display"), {"theme": "system"})
        page = self.client.get(reverse("accounts:display"))
        self.assertContains(page, 'data-theme="system"')
        self.assertContains(page, 'data-text-size="normal"')
        self.assertContains(page, 'value="system" checked')

    def test_each_person_keeps_their_own(self):
        self.client.post(reverse("accounts:theme"), {"theme": "dark", "next": "/"})
        other = self.client_class()
        login_verified(other, make_staff(LAB_STAFF, "lab"))
        self.assertContains(other.get(reverse("lab:my_work")), 'data-theme="light"')


class SidebarTests(TestCase):
    def test_open_section_and_role_sections(self):
        owner = make_staff(OWNER, "owner")
        login_verified(self.client, owner)
        page = self.client.get(reverse("parties:index")).content.decode()
        self.assertIn('data-nav-group="business" open', page)
        self.assertNotIn('data-nav-group="money" open', page)
        reception = self.client_class()
        login_verified(reception, make_staff(RECEPTION, "desk"))
        page = reception.get(reverse("intake:inward_new")).content.decode()
        self.assertIn('data-nav-group="lab" open', page)
        self.assertNotIn('data-nav-group="money"', page)   # reception has no billing pages, so no billing section

    def test_nav_section(self):
        self.assertEqual(nav_section("inward"), "lab")
        self.assertEqual(nav_section("cash_bank"), "money")
        self.assertEqual(nav_section("dashboard"), "")


class DarkStylesUpToDate(SimpleTestCase):
    def test_generated_file_matches_the_stylesheets(self):
        """Fails if a stylesheet changed without running `python manage.py make_dark_css`."""
        out = Path(settings.BASE_DIR) / "static" / "css" / "theme-dark.css"
        before = out.read_text(encoding="utf-8")
        try:
            call_command("make_dark_css", stdout=StringIO())
            self.assertEqual(out.read_text(encoding="utf-8"), before, "Run: python manage.py make_dark_css")
        finally:
            out.write_text(before, encoding="utf-8")
