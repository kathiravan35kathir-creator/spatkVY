"""Settings → Templates: built-ins, guided editing, defaults, previews, and that printing and messages follow them."""
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.roles import LAB_STAFF, OWNER
from apps.core import doc_templates as dt
from apps.core.models import DocumentTemplate, ensure_builtin_templates
from apps.core.previews import _sample_document
from apps.core.testing import login_verified, make_staff


def form_data(template, **changes):
    values = template.values()
    data = {"name": template.name, "design": template.design}
    for option in dt.options_for(template.kind):
        value = changes.get(option.key, values[option.key])
        if option.type == "bool":
            if value:
                data[f"o_{option.key}"] = "on"
        else:
            data[f"o_{option.key}"] = value
    return data


class TemplateSettingsTests(TestCase):
    def setUp(self):
        ensure_builtin_templates()
        self.owner = make_staff(OWNER, "boss")
        login_verified(self.client, self.owner)

    def test_every_kind_has_builtins_and_one_default(self):
        for kind in dt.KINDS:
            rows = DocumentTemplate.objects.filter(kind=kind)
            self.assertGreaterEqual(rows.filter(builtin=True).count(), 2, kind)
            self.assertEqual(rows.filter(is_default=True).count(), 1, kind)
        ensure_builtin_templates()  # idempotent
        self.assertEqual(DocumentTemplate.objects.filter(kind="invoice").count(), len(dt.DESIGNS["billing"]))

    def test_settings_pages_render(self):
        self.assertContains(self.client.get(reverse("core:settings")), "Templates")
        page = self.client.get(reverse("core:templates"))
        for kind in dt.KINDS.values():
            self.assertContains(page, kind.label)
        for template in DocumentTemplate.objects.all():
            self.assertEqual(self.client.get(reverse("core:template_edit", args=[template.pk])).status_code, 200)
            preview = self.client.get(reverse("core:template_preview", args=[template.pk]))
            self.assertEqual(preview.status_code, 200, template)
            self.assertEqual(preview["X-Frame-Options"], "SAMEORIGIN")
            self.assertIn("frame-ancestors 'self'", preview["Content-Security-Policy"])

    def test_customise_stores_only_changes_and_prints_them(self):
        invoice = DocumentTemplate.objects.get(kind="invoice", is_default=True)
        response = self.client.post(reverse("core:template_edit", args=[invoice.pk]), form_data(
            invoice, accent_color="#AA3300", title="Bill", show_hsn=False, footer_text="Thank you for your business"))
        self.assertRedirects(response, reverse("core:template_edit", args=[invoice.pk]))
        invoice.refresh_from_db()
        self.assertEqual(invoice.options, {"accent_color": "#aa3300", "title": "Bill", "show_hsn": False,
                                           "footer_text": "Thank you for your business"})
        from apps.billing.pdf import document_html
        html = document_html(_sample_document("invoice"), template=invoice)
        self.assertIn("--accent: #aa3300", html)
        self.assertIn(">Bill</h2>", html)
        self.assertNotIn("SAC/HSN", html)
        self.assertIn("Thank you for your business", html)

    def test_bad_values_refused(self):
        invoice = DocumentTemplate.objects.get(kind="invoice", is_default=True)
        response = self.client.post(reverse("core:template_edit", args=[invoice.pk]), form_data(invoice, accent_color="red;}body{x"))
        self.assertContains(response, "Use a colour like")
        message = DocumentTemplate.objects.get(kind="msg_report_ready", is_default=True)
        response = self.client.post(reverse("core:template_edit", args=[message.pk]),
                                    form_data(message, sms_text="Hi {name.__class__} {password}", whatsapp_name="Bad Name"))
        self.assertContains(response, "Unknown field")
        self.assertContains(response, "lower-case letters")
        message.refresh_from_db()
        self.assertEqual(message.options, {})

    def test_messages_use_the_edited_wording_and_never_evaluate_text(self):
        message = DocumentTemplate.objects.get(kind="msg_report_ready", is_default=True)
        self.client.post(reverse("core:template_edit", args=[message.pk]), form_data(
            message, sms_text="Hello {name}, {sample_code} done. {url}", email_subject="Ready: {test}",
            email_body="Hi {name}\n\n{url}\n\nBye <b>{company}</b>"))
        from apps.notify.templates import render
        out = render("report_ready", {"name": "Asha", "sample_code": "SVY-1", "test": "XRD", "url": "https://p.example/"})
        self.assertEqual(out["sms_text"], "Hello Asha, SVY-1 done. https://p.example/")
        self.assertEqual(out["email_subject"], "Ready: XRD")
        self.assertIn("Open link", out["email_html"])
        self.assertIn("&lt;b&gt;", out["email_html"])  # typed markup is shown, not run
        self.assertEqual(dt.fill("{name.__class__} {name}", {"name": "A"}, ("name",)), "{name.__class__} A")

    def test_design_change_resets_options(self):
        copy_url = reverse("core:template_copy", args=[DocumentTemplate.objects.get(kind="invoice", design="classic").pk])
        copy = DocumentTemplate.objects.get(pk=self.client.post(copy_url).url.rstrip("/").split("/")[-1])
        self.assertFalse(copy.builtin)
        self.client.post(reverse("core:template_edit", args=[copy.pk]), form_data(copy, title="Mine"))
        copy.refresh_from_db()
        self.assertEqual(copy.options, {"title": "Mine"})
        data = form_data(copy, title="Mine")
        data["design"] = "modern"
        self.client.post(reverse("core:template_edit", args=[copy.pk]), data)
        copy.refresh_from_db()
        self.assertEqual((copy.design, copy.options), ("modern", {}))

    def test_default_copy_reset_delete(self):
        modern = DocumentTemplate.objects.get(kind="invoice", design="modern")
        self.client.post(reverse("core:template_default", args=[modern.pk]))
        self.assertEqual(DocumentTemplate.for_kind("invoice").pk, modern.pk)
        self.assertEqual(DocumentTemplate.objects.filter(kind="invoice", is_default=True).count(), 1)
        # built-in and default cannot be deleted
        self.client.post(reverse("core:template_delete", args=[modern.pk]))
        self.assertTrue(DocumentTemplate.objects.filter(pk=modern.pk).exists())
        copy_pk = self.client.post(reverse("core:template_copy", args=[modern.pk])).url.rstrip("/").split("/")[-1]
        self.client.post(reverse("core:template_delete", args=[copy_pk]))
        self.assertFalse(DocumentTemplate.objects.filter(pk=copy_pk).exists())
        modern.options = {"title": "X"}
        modern.save()
        self.client.post(reverse("core:template_reset", args=[modern.pk]))
        modern.refresh_from_db()
        self.assertEqual(modern.options, {})

    def test_lab_staff_cannot_open_or_change_templates(self):
        staff = make_staff(LAB_STAFF, "tech")
        login_verified(self.client, staff)
        invoice = DocumentTemplate.objects.get(kind="invoice", is_default=True)
        self.assertEqual(self.client.get(reverse("core:templates")).status_code, 403)
        self.assertEqual(self.client.post(reverse("core:template_edit", args=[invoice.pk]), form_data(invoice, title="Hacked")).status_code, 403)
        self.assertEqual(self.client.post(reverse("core:template_default", args=[invoice.pk])).status_code, 403)
        self.assertNotContains(self.client.get(reverse("core:settings")), "Designs for invoices")

    def test_report_and_label_follow_their_templates(self):
        from apps.core.previews import _label_preview, _report_preview
        report = DocumentTemplate.objects.get(kind="test_report", design="certificate")
        report.options = {"show_customer": False, "signatory_name": "Dr. Kumar"}
        html = _report_preview(report)
        self.assertIn("Test certificate", html)
        self.assertIn("Crystallite size", html)
        self.assertIn("Dr. Kumar", html)
        self.assertNotIn("<h3>Customer</h3>", html)
        small = DocumentTemplate.objects.get(kind="label", design="small")
        html = _label_preview(small)
        self.assertIn("labels--38x25", html)
        self.assertNotIn("Example Materials", html)  # customer hidden on the small label

    def test_desktop_gets_the_default_label_template(self):
        large = DocumentTemplate.objects.get(kind="label", design="large")
        self.client.post(reverse("core:template_default", args=[large.pk]))
        api = APIClient()
        api.force_authenticate(self.owner)
        data = api.get("/api/v1/lookups/").json()["label_template"]
        self.assertEqual((data["label_size"], data["width_mm"], data["height_mm"]), ("100x50", 100, 50))


class InvoiceDesignTests(TestCase):
    """Vyapar-style designs: 8 billing designs, each prints every document and receipt; options change the print;
    the gallery shows each design with a large preview; the editor shows its options in sections."""

    def setUp(self):
        ensure_builtin_templates()
        self.owner = make_staff(OWNER, "boss")
        login_verified(self.client, self.owner)

    def test_at_least_six_designs_and_each_renders(self):
        self.assertGreaterEqual(len(dt.DESIGNS["billing"]), 6)
        for kind in ("invoice", "quotation", "receipt"):
            for template in DocumentTemplate.objects.filter(kind=kind):
                response = self.client.get(reverse("core:template_preview", args=[template.pk]))
                self.assertEqual(response.status_code, 200, (kind, template.design))
                self.assertContains(response, f"theme-{template.design}")
                self.assertContains(response, "<table")

    def test_options_change_the_print(self):
        template = DocumentTemplate.objects.get(kind="invoice", design="classic")
        url = reverse("core:template_preview", args=[template.pk])
        data = form_data(template, accent_color="#b91c1c", table_style="grid", header_align="center", text_size="large",
                         top_margin="30", show_receiver_sign=True, show_total_qty=True, show_terms=False)
        html = self.client.post(url, data).content.decode()
        for expected in ("--accent: #b91c1c", "tbl-grid", "align-center", "10.5pt", "+ 30mm", "Receiver's signature", "Total quantity"):
            self.assertIn(expected, html)
        self.assertNotIn("<b>Terms:</b>", html)
        self.assertIn("<b>Terms:</b>", self.client.get(url).content.decode())

    def test_gallery_and_choosing_a_design(self):
        gallery = self.client.get(reverse("core:template_gallery", args=["invoice"]))
        for name in ("Bold header", "GST boxed", "Minimal", "Professional"):
            self.assertContains(gallery, name)
        bold = DocumentTemplate.objects.get(kind="invoice", design="bold")
        response = self.client.post(reverse("core:template_default", args=[bold.pk]), {"back": "gallery"})
        self.assertRedirects(response, reverse("core:template_gallery", args=["invoice"]) + f"?selected={bold.pk}")
        self.assertEqual(DocumentTemplate.for_kind("invoice").design, "bold")
        self.assertEqual(self.client.get(reverse("core:template_gallery", args=["label"])).status_code, 404)

    def test_editor_sections_and_swatches(self):
        template = DocumentTemplate.objects.get(kind="invoice", design="gst")
        page = self.client.get(reverse("core:template_edit", args=[template.pk]))
        for text in ("Look and colour", "Items table", "Footer and signature", "data-swatch=\"#004c91\"", "data-live-preview", "design-strip"):
            self.assertContains(page, text)

    def test_company_logo_everywhere_without_an_upload(self):
        template = DocumentTemplate.objects.get(kind="invoice", design="modern")
        self.assertContains(self.client.get(reverse("core:template_preview", args=[template.pk])), "data:image/jpeg;base64,")
        page = self.client.get(reverse("core:settings"))
        self.assertContains(page, "img/sparkvy-mark.svg")
        self.assertContains(page, 'rel="icon"')
