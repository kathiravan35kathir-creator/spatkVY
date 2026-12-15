from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditLog, NumberSeries
from apps.core.testing import login_verified


class ShellRouteTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("admin", "admin@example.com", "StrongPass123!")
        login_verified(self.client, self.user)

    def test_dashboard_renders(self):
        response = self.client.get(reverse("core:dashboard"))
        self.assertContains(response, "Laboratory dashboard")
        self.assertContains(self.client.get(reverse("core:dashboard_live")), "Samples in lab")

    def test_custom_404(self):
        response = self.client.get("/not-a-real-page/")
        self.assertContains(response, "Page not found", status_code=404)

    def test_security_headers(self):
        response = self.client.get(reverse("core:dashboard"))
        self.assertIn("default-src 'self'", response["Content-Security-Policy"])
        self.assertEqual(response["X-Frame-Options"], "DENY")

    def test_company_settings_and_audit_pages(self):
        response = self.client.post(reverse("core:company"), {"legal_name": "Sparkvy Labs", "short_name": "Sparkvy", "sample_prefix": "svy", "form_link_hours": 48, "gst_type": "regular", "state_code": "33", "invoice_prefix": "svy", "invoice_theme": "classic", "invoice_due_days": 15, "quotation_valid_days": 30})
        self.assertEqual(response.status_code, 302)
        self.assertContains(self.client.get(reverse("core:audit")), "Updated")


class NumberSeriesTests(TestCase):
    def test_sequential_per_period(self):
        self.assertEqual([NumberSeries.take("sample", "2612") for _ in range(3)], [1, 2, 3])
        self.assertEqual(NumberSeries.take("sample", "2701"), 1)


class AuditLogTests(TestCase):
    def test_append_only(self):
        entry = AuditLog.objects.create(action=AuditLog.Action.EXPORT)
        with self.assertRaises(RuntimeError):
            entry.save()
        with self.assertRaises(RuntimeError):
            entry.delete()


class ExcelExportTests(TestCase):
    def test_formula_injection_is_neutralised(self):
        from apps.core.exports import _safe
        self.assertEqual(_safe("=HYPERLINK(\"x\")"), "'=HYPERLINK(\"x\")")
        self.assertEqual(_safe("Normal"), "Normal")
        self.assertEqual(_safe(5), 5)


class SidebarMenuTests(TestCase):
    """Every sidebar link, when opened, highlights exactly its own menu item (Receipts, POS and Books used to light two)."""

    def test_each_menu_link_highlights_only_itself(self):
        import re
        from apps.accounts.roles import OWNER
        from apps.billing.testing import setup_company
        from apps.core.testing import login_verified, make_staff
        item = re.compile(r'<a class="nav-item([^"]*)" href="([^"]+)"')
        setup_company()
        login_verified(self.client, make_staff(OWNER, "owner"))
        links = [href for _cls, href in item.findall(self.client.get("/").content.decode())]
        self.assertGreater(len(links), 20)
        for href in links:
            response = self.client.get(href, follow=True)
            self.assertEqual(response.status_code, 200, href)
            active = [h for cls, h in item.findall(response.content.decode()) if "is-active" in cls]
            self.assertEqual(active, [href], href)
