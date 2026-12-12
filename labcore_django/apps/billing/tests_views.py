"""Billing screens, and the customer-isolation tests for billing data and share links."""
import datetime
from decimal import Decimal as D
from unittest import mock

from django.db import DatabaseError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import ACCOUNTS, LAB_STAFF, OWNER
from apps.core import factories
from apps.core.testing import login_verified, make_staff
from apps.ledger import services as ledger
from apps.ledger.models import Account, FinancialYear
from apps.parties.models import Party
from apps.portal.tests import PORTAL, as_portal

from . import services as billing
from .models import Allocation, Document, Line, Payment, Share
from .share import hash_token, share
from .testing import priced_test, sample_request, setup_company

T, S = Document.Type, Document.Status
FAKE_PDF = mock.patch("apps.billing.share.pdf.document_pdf", return_value=factories.PDF_BYTES)


def editor_post(customer, lines, action="draft", **header):
    data = {"customer": str(customer.pk), "date": timezone.localdate().isoformat(), "customer_reference": "", "notes": "", "terms": "",
            "bill_discount": "", "action": action, "lines-TOTAL_FORMS": str(len(lines)), "lines-INITIAL_FORMS": "0",
            "lines-MIN_NUM_FORMS": "1", "lines-MAX_NUM_FORMS": "1000", **header}
    for i, (desc, qty, rate, gst) in enumerate(lines):
        data.update({f"lines-{i}-description": desc, f"lines-{i}-qty": qty, f"lines-{i}-rate": rate, f"lines-{i}-gst_rate": gst,
                     f"lines-{i}-unit": "test", f"lines-{i}-sac_hsn": "998346", f"lines-{i}-discount_pct": "", f"lines-{i}-item": "",
                     f"lines-{i}-test_job": ""})
    return data


class BillingScreenTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_company()
        cls.owner = make_staff(OWNER, "owner")
        cls.acc = make_staff(ACCOUNTS, "acc")
        cls.tech = make_staff(LAB_STAFF, "tech")
        cls.cv = priced_test("CV", "Cyclic Voltammetry", industry=1000, academy=600)
        cls.party, cls.contact = factories.customer("Demo University")
        cls.party.state_code, cls.party.customer_category = "33", Party.CustomerCategory.ACADEMY
        cls.party.save()

    def setUp(self):
        login_verified(self.client, self.acc)

    def test_create_and_issue_from_editor(self):
        response = self.client.post(reverse("billing:new", args=["invoices"]),
                                    editor_post(self.party, [("Cyclic Voltammetry", "2", "500", "18")], action="issue"))
        doc = Document.objects.get()
        self.assertRedirects(response, doc.get_absolute_url())
        self.assertEqual((doc.status, doc.taxable, doc.cgst, doc.total), (S.ISSUED, D("1000.00"), D("90.00"), D("1180.00")))
        self.assertTrue(doc.number.startswith("SVY/"))
        page = self.client.get(doc.get_absolute_url())
        self.assertContains(page, doc.number)
        self.assertContains(page, "Record payment")
        self.assertContains(self.client.get(reverse("billing:list", args=["invoices"])), doc.number)
        html = self.client.get(reverse("billing:pdf", args=[doc.pk]), {"format": "html"})
        self.assertContains(html, doc.number)
        self.assertContains(html, "998346")

    def test_editor_rejects_empty_lines_and_keeps_input(self):
        response = self.client.post(reverse("billing:new", args=["quotations"]), editor_post(self.party, [("", "", "", "18")]))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Document.objects.exists())

    def test_issued_document_cannot_be_edited(self):
        doc = billing.issue(billing.create_draft(T.INVOICE, self.party, user=self.acc, lines=[billing.LineData("x", D(1), D(100), D(18))]), self.acc)
        response = self.client.post(reverse("billing:edit", args=[doc.pk]), editor_post(self.party, [("changed", "1", "1", "18")]))
        self.assertRedirects(response, doc.get_absolute_url())
        self.assertEqual(Document.objects.get(pk=doc.pk).lines.get().description, "x")

    def test_cancel_needs_reason_and_reverses(self):
        doc = billing.issue(billing.create_draft(T.INVOICE, self.party, user=self.acc, lines=[billing.LineData("x", D(1), D(100), D(18))]), self.acc)
        self.client.post(reverse("billing:cancel", args=[doc.pk]), {"reason": ""})
        self.assertEqual(Document.objects.get(pk=doc.pk).status, S.ISSUED)
        self.client.post(reverse("billing:cancel", args=[doc.pk]), {"reason": "Duplicate"})
        self.assertEqual(Document.objects.get(pk=doc.pk).status, S.CANCELLED)
        self.assertEqual(ledger.party_balance(self.party), D("0"))

    def test_invoice_from_sample_request_then_verify_payment(self):
        req = sample_request(self.party, self.contact, [self.cv], category="academy")
        req.payment_reference, req.payment_amount = "UTR123456", D("708")
        req.save(update_fields=["payment_reference", "payment_amount"])
        detail = self.client.get(reverse("intake:request_detail", args=[req.pk]))
        self.assertContains(detail, "Create invoice")
        self.assertContains(detail, "Payment declared, not verified")
        self.assertContains(detail, "Verify payment")

        response = self.client.post(reverse("billing:from_request", args=[req.pk]), {"type": "invoice"})
        doc = Document.objects.get(sample_request=req)
        self.assertRedirects(response, reverse("billing:edit", args=[doc.pk]))
        self.client.post(reverse("billing:issue", args=[doc.pk]))
        doc.refresh_from_db()
        self.assertEqual(doc.total, D("708.00"))  # 600 + 18%

        form = self.client.get(reverse("billing:payment_new"), {"request": req.pk})
        self.assertContains(form, "UTR123456")
        self.assertContains(form, doc.number)
        bank = ledger.system_account(Account.Kind.BANK)
        response = self.client.post(reverse("billing:payment_new") + f"?request={req.pk}", {
            "customer": str(self.party.pk), "date": timezone.localdate().isoformat(), "mode": "upi", "account": str(bank.pk),
            "amount": "708", "tds_amount": "", "reference": "UTR123456", "cheque_no": "", "cheque_date": "", "notes": "",
            f"alloc-{doc.pk}": "708"})
        payment = Payment.objects.get()
        self.assertRedirects(response, payment.get_absolute_url())
        doc.refresh_from_db()
        self.assertEqual((doc.status, doc.balance_due), (S.PAID, D("0.00")))
        self.assertEqual(payment.sample_request, req)
        self.assertContains(self.client.get(reverse("intake:request_detail", args=[req.pk])), payment.number)
        login_verified(self.client, self.tech)
        sample = req.samples.first()
        self.assertNotContains(self.client.get(reverse("lab:sample", args=[sample.sample_code])), "Payment is not verified")

    def test_lab_sample_page_warns_when_unpaid(self):
        req = sample_request(self.party, self.contact, [self.cv])
        login_verified(self.client, self.tech)
        page = self.client.get(reverse("lab:sample", args=[req.samples.first().sample_code]))
        self.assertContains(page, "Payment is not verified")

    def test_receipt_with_tds_and_advance(self):
        doc = billing.issue(billing.create_draft(T.INVOICE, self.party, user=self.acc, lines=[billing.LineData("x", D(1), D(1000), D(18))]), self.acc)
        bank = ledger.system_account(Account.Kind.BANK)
        self.client.post(reverse("billing:payment_new"), {
            "customer": str(self.party.pk), "date": timezone.localdate().isoformat(), "mode": "bank", "account": str(bank.pk),
            "amount": "1500", "tds_amount": "100", "reference": "NEFT1", "cheque_no": "", "cheque_date": "", "notes": "",
            f"alloc-{doc.pk}": "1180"})
        payment = Payment.objects.get()
        self.assertEqual(payment.unallocated, D("420.00"))
        page = self.client.get(payment.get_absolute_url())
        self.assertContains(page, "Apply advance")
        self.assertEqual(ledger.party_balance(self.party), D("-420.00"))

    def test_books_lock_owner_only_and_blocks_posting(self):
        fy = FinancialYear.for_date(timezone.localdate())
        self.assertEqual(self.client.post(reverse("billing:books"), {"form": "lock", "fy": fy.pk, "locked_until": timezone.localdate().isoformat()}).status_code, 404)
        login_verified(self.client, self.owner)
        self.client.post(reverse("billing:books"), {"form": "lock", "fy": fy.pk, "locked_until": timezone.localdate().isoformat()})
        fy.refresh_from_db()
        self.assertEqual(fy.locked_until, timezone.localdate())
        draft = billing.create_draft(T.INVOICE, self.party, user=self.owner, lines=[billing.LineData("x", D(1), D(100), D(18))])
        self.client.post(reverse("billing:issue", args=[draft.pk]))
        self.assertEqual(Document.objects.get(pk=draft.pk).status, S.DRAFT)
        outside = (fy.end_date + datetime.timedelta(days=1)).isoformat()
        self.client.post(reverse("billing:books"), {"form": "lock", "fy": fy.pk, "locked_until": outside})
        fy.refresh_from_db()
        self.assertEqual(fy.locked_until, timezone.localdate())

    def test_bank_account_added_by_owner(self):
        login_verified(self.client, self.owner)
        self.client.post(reverse("billing:books"), {"form": "bank", "name": "HDFC current", "bank_name": "HDFC", "account_number": "50200012345678", "ifsc": "HDFC0001234"})
        account = Account.objects.get(name="HDFC current")
        self.assertEqual((account.kind, account.code), (Account.Kind.BANK, "1011"))
        self.assertContains(self.client.get(reverse("billing:books")), "…5678")

    @FAKE_PDF
    def test_share_stores_pdf_and_sends_link(self, _pdf):
        doc = billing.issue(billing.create_draft(T.INVOICE, self.party, user=self.acc, lines=[billing.LineData("x", D(1), D(100), D(18))]), self.acc)
        response = self.client.post(reverse("billing:share", args=[doc.pk]), {"channel": ["email"], "email": "lab@uni.example", "mobile": ""})
        self.assertRedirects(response, doc.get_absolute_url())
        record = Share.objects.get()
        self.assertEqual((record.customer_id, record.pdf.customer_id), (self.party.pk, self.party.pk))
        self.assertEqual(len(record.token_hash), 64)

    def test_lab_staff_cannot_reach_billing(self):
        login_verified(self.client, self.tech)
        for url in (reverse("billing:dashboard"), reverse("billing:list", args=["invoices"]), reverse("billing:payments"), reverse("billing:books")):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_screens_render(self):
        login_verified(self.client, self.owner)
        for url in (reverse("billing:dashboard"), reverse("billing:new", args=["quotations"]), reverse("billing:new", args=["proformas"]),
                    reverse("billing:list", args=["credit-notes"]), reverse("billing:payment_new"), reverse("billing:books"), reverse("core:company")):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(reverse("billing:list", args=["invoices"]), {"export": "xlsx"}).status_code, 200)
        self.assertEqual(self.client.get(reverse("billing:list", args=["nonsense"])).status_code, 404)


class CompanySettingsBillingTests(TestCase):
    def setUp(self):
        login_verified(self.client, make_staff(OWNER, "owner"))

    def post(self, **changes):
        data = {"legal_name": "SparkVy", "short_name": "SparkVy", "sample_prefix": "SVY", "form_link_hours": 72, "gst_type": "regular",
                "state_code": "33", "invoice_prefix": "SVY", "invoice_theme": "classic", "invoice_due_days": 15, "quotation_valid_days": 30, **changes}
        return self.client.post(reverse("core:company"), data)

    def test_gstin_checksum_and_state_must_match(self):
        from .testing import COMPANY_GSTIN, KARNATAKA_GSTIN
        self.assertEqual(self.post(gstin=COMPANY_GSTIN[:-1] + ("A" if COMPANY_GSTIN[-1] != "A" else "B")).status_code, 200)
        self.assertContains(self.post(gstin=KARNATAKA_GSTIN), "the state must be 29")
        self.assertEqual(self.post(gstin=COMPANY_GSTIN.lower(), pan=COMPANY_GSTIN[2:12], bank_ifsc="hdfc0001234", upi_id="sparkvy@okaxis").status_code, 302)
        from apps.core.models import CompanyProfile
        profile = CompanyProfile.get()
        self.assertEqual((profile.gstin, profile.bank_ifsc), (COMPANY_GSTIN, "HDFC0001234"))

    def test_logo_upload_is_validated_and_not_customer_owned(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.core.models import CompanyProfile
        bad = SimpleUploadedFile("logo.png", b"not an image", content_type="image/png")
        self.assertEqual(self.post(logo_upload=bad).status_code, 200)
        good = SimpleUploadedFile("logo.png", factories.PNG_BYTES, content_type="image/png")
        self.assertEqual(self.post(logo_upload=good).status_code, 302)
        logo = CompanyProfile.get().logo
        self.assertIsNotNone(logo)
        self.assertIsNone(logo.customer_id)
        self.post(remove_logo="on")
        self.assertIsNone(CompanyProfile.get().logo)


class BillingIsolationBase(TestCase):
    """Customer A must never see customer B's invoices, receipts or share links (RLS, role app_portal)."""

    @classmethod
    def setUpTestData(cls):
        setup_company()
        cls.user = make_staff(ACCOUNTS, "acc")
        cls.a, _ = factories.customer("Alpha", "9876500201", "a@example.com")
        cls.b, _ = factories.customer("Beta", "9876500202", "b@example.com")
        bank = ledger.system_account(Account.Kind.BANK)
        cls.docs, cls.tokens = {}, {}
        for key, party in (("a", cls.a), ("b", cls.b)):
            doc = billing.issue(billing.create_draft(T.INVOICE, party, user=cls.user, lines=[billing.LineData("x", D(1), D(100), D(18))]), cls.user)
            billing.record_payment(party, date=timezone.localdate(), mode="bank", account=bank, amount=D("50"), allocations=[(doc, D("50"))], user=cls.user)
            raw = f"token-{key}-" + "x" * 30
            with FAKE_PDF, mock.patch("apps.billing.share.secrets.token_urlsafe", return_value=raw):
                share(doc, channels=["email"], email=f"{key}@example.com", user=cls.user)
            cls.docs[key], cls.tokens[key] = doc, raw


class BillingIsolationTests(BillingIsolationBase):
    def test_portal_role_sees_only_own_billing_rows(self):
        for model in (Document, Line, Payment, Allocation):
            with self.subTest(model=model.__name__):
                with as_portal(self.a.pk):
                    self.assertEqual(set(model.objects.values_list("customer_id", flat=True)), {self.a.pk})
                with as_portal(None):
                    self.assertEqual(model.objects.count(), 0)

    def test_share_rows_need_their_own_token(self):
        with as_portal(self.a.pk):
            self.assertEqual(Share.objects.count(), 0)  # customer context alone does not expose links
        with as_portal(None, ""):
            from apps.portal import rls
            rls.set_share_token(hash_token(self.tokens["a"]))
            self.assertEqual(list(Share.objects.values_list("customer_id", flat=True)), [self.a.pk])

    def test_portal_cannot_write_billing_or_read_ledger(self):
        with as_portal(self.a.pk):
            with self.assertRaises(DatabaseError):
                with transaction.atomic():
                    Document.objects.filter(pk=self.docs["a"].pk).update(total=0)
            for table in ("ledger_entry", "ledger_voucher", "ledger_account"):
                with self.subTest(table=table):
                    with self.assertRaises(DatabaseError):
                        with transaction.atomic():
                            from django.db import connection
                            with connection.cursor() as cursor:
                                cursor.execute(f"SELECT * FROM {table} LIMIT 1")


@PORTAL
class ShareLinkTests(BillingIsolationBase):
    def test_valid_link_serves_pdf_once_marked_opened(self):
        response = self.client.get(f"/i/{self.tokens['a']}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(b"".join(response.streaming_content), factories.PDF_BYTES)
        self.assertIsNotNone(Share.objects.get(document=self.docs["a"]).opened_at)
        self.assertIsNone(Share.objects.get(document=self.docs["b"]).opened_at)

    def test_forged_token_is_404(self):
        self.assertEqual(self.client.get("/i/forged-token-value/").status_code, 404)
        self.assertEqual(self.client.get(f"/i/{self.tokens['a']}x/").status_code, 404)

    def test_expired_link_is_410(self):
        Share.objects.filter(document=self.docs["b"]).update(expires_at=timezone.now() - datetime.timedelta(minutes=1))
        self.assertEqual(self.client.get(f"/i/{self.tokens['b']}/").status_code, 410)
