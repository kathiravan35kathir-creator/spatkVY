"""Share asks WhatsApp OR Email; email (Gmail SMTP) carries the PDF; email counts as set up only with an account."""
from decimal import Decimal as D
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.roles import ACCOUNTS, OWNER
from apps.core import doc_templates as dt
from apps.core import factories
from apps.core.testing import login_verified, make_staff
from apps.notify.models import MessageLog
from apps.notify.providers.registry import is_live

from . import services as billing
from .models import Document
from .testing import setup_company

T = Document.Type
FAKE_PDF = mock.patch("apps.billing.share.pdf.document_pdf", return_value=factories.PDF_BYTES)
GMAIL = dict(NOTIFY_SIMULATE=False, EMAIL_PROVIDER="smtp", EMAIL_HOST="smtp.gmail.com",
             EMAIL_HOST_USER="lab@example.com", EMAIL_HOST_PASSWORD="test-app-password")


class ShareByEmailTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_company()
        cls.acc = make_staff(ACCOUNTS, "acc")
        cls.party, _ = factories.customer("Demo University", "9876500301", "buyer@uni.example")

    def setUp(self):
        login_verified(self.client, self.acc)
        self.doc = billing.issue(billing.create_draft(T.INVOICE, self.party, user=self.acc,
                                                      lines=[billing.LineData("XRD", D(1), D(100), D(18))]), self.acc)

    def test_share_box_asks_whatsapp_or_email(self):
        page = self.client.get(self.doc.get_absolute_url())
        self.assertContains(page, "How do you want to send it?")
        self.assertContains(page, 'type="radio" name="channel" value="whatsapp"')
        self.assertContains(page, 'type="radio" name="channel" value="email"')

    @override_settings(**GMAIL)
    @FAKE_PDF
    def test_email_carries_the_pdf_and_only_email_is_sent(self, _pdf):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("billing:share", args=[self.doc.pk]),
                             {"channel": ["email", "whatsapp"], "email": "buyer@uni.example", "mobile": "9876500301"})
        self.assertEqual(list(MessageLog.objects.values_list("channel", flat=True)), ["email"])   # one way at a time
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["buyer@uni.example"])
        (name, content, mimetype), = message.attachments
        self.assertTrue(name.endswith(".pdf"))
        self.assertEqual((content, mimetype), (factories.PDF_BYTES, "application/pdf"))

    @override_settings(NOTIFY_SIMULATE=False, EMAIL_PROVIDER="smtp", EMAIL_HOST="smtp.gmail.com", EMAIL_HOST_USER="", EMAIL_HOST_PASSWORD="")
    def test_gmail_without_account_is_not_set_up(self):
        self.assertFalse(is_live("email"))
        response = self.client.post(reverse("billing:share", args=[self.doc.pk]), {"channel": ["email"], "email": "buyer@uni.example"}, follow=True)
        self.assertContains(response, "not set up")
        self.assertEqual(len(mail.outbox), 0)


class TestEmailButtonTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_company()
        cls.owner = make_staff(OWNER, "owner")
        cls.acc = make_staff(ACCOUNTS, "acc")

    @override_settings(**GMAIL)
    def test_owner_sends_a_test_email(self):
        login_verified(self.client, self.owner)
        self.assertContains(self.client.get(reverse("integrations:index")), "Send test email")
        response = self.client.post(reverse("integrations:test_email"), {"to": "owner@example.com"}, follow=True)
        self.assertContains(response, "Test email sent to owner@example.com")
        self.assertEqual(mail.outbox[0].subject, "SparkVy test email")

    @override_settings(NOTIFY_SIMULATE=False, EMAIL_PROVIDER="console")
    def test_not_set_up_shows_steps_and_sends_nothing(self):
        login_verified(self.client, self.owner)
        self.assertContains(self.client.get(reverse("integrations:index")), "myaccount.google.com/apppasswords")
        response = self.client.post(reverse("integrations:test_email"), {"to": "owner@example.com"}, follow=True)
        self.assertContains(response, "Email is not set up yet")
        self.assertEqual(len(mail.outbox), 0)

    def test_only_owner_can_send(self):
        login_verified(self.client, self.acc)
        self.assertEqual(self.client.post(reverse("integrations:test_email"), {"to": "x@example.com"}).status_code, 403)


class DesignTests(TestCase):
    def test_eighteen_billing_and_six_report_designs_with_quote_line(self):
        self.assertGreaterEqual(len(dt.DESIGNS["billing"]), 18)
        self.assertGreaterEqual(len(dt.DESIGNS["report"]), 6)
        self.assertIn("quote_text", {o.key for o in dt.options_for("invoice")})
        self.assertIn("quote_text", {o.key for o in dt.options_for("test_report")})
        values = dt.effective("invoice", "classic", {"quote_text": "  Precision   you can trust. "})
        self.assertEqual(values["quote_text"], "Precision you can trust.")


class QuotationDesignAndQuoteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from apps.core.models import ensure_builtin_templates
        setup_company()
        ensure_builtin_templates()
        cls.owner = make_staff(OWNER, "owner")

    def setUp(self):
        login_verified(self.client, self.owner)

    def test_quotation_has_its_own_designs_and_default(self):
        from apps.core.models import DocumentTemplate
        gallery = self.client.get(reverse("core:template_gallery", args=["quotation"]))
        for name in ("Royal", "Aurora", "Heritage", "Laboratory"):
            self.assertContains(gallery, name)
        invoice_default = DocumentTemplate.objects.get(kind="invoice", is_default=True)
        royal = DocumentTemplate.objects.get(kind="quotation", design="royal", builtin=True)
        self.client.post(reverse("core:template_default", args=[royal.pk]), {"back": "gallery"})
        self.assertEqual(DocumentTemplate.objects.get(kind="quotation", is_default=True).pk, royal.pk)
        self.assertEqual(DocumentTemplate.objects.get(kind="invoice", is_default=True).pk, invoice_default.pk)
        page = self.client.get(reverse("core:templates"))
        self.assertLess(page.content.index(b"<h3>Tax invoice</h3>"), page.content.index(b"<h3>Quotation</h3>"))

    def test_quote_line_set_in_editor_prints_under_document(self):
        from apps.core.models import DocumentTemplate
        template = DocumentTemplate.objects.get(kind="invoice", design="classic", builtin=True)
        edit = self.client.get(reverse("core:template_edit", args=[template.pk]))
        self.assertContains(edit, "Quote or thank-you line")
        template.options = {**template.options, "quote_text": "Precision you can trust."}
        template.save()
        preview = self.client.get(reverse("core:template_preview", args=[template.pk]))
        self.assertContains(preview, '<div class="quote">Precision you can trust.</div>', html=False)
        report = DocumentTemplate.objects.get(kind="test_report", design="scientific", builtin=True)
        self.assertContains(self.client.get(reverse("core:template_preview", args=[report.pk])), "Precision you can trust.")
