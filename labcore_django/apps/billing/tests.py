"""SparkVy Billing service tests: documents, numbering, ledger posting, receipts, credit notes."""
import datetime
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from apps.core import factories
from apps.core.models import CompanyProfile
from apps.ledger import services as ledger
from apps.ledger.models import Account, FinancialYear, Voucher
from apps.parties.models import Party

from . import services as billing
from .models import Document, Line, Payment
from .testing import KARNATAKA_GSTIN, priced_test, sample_request, setup_company

T, S = Document.Type, Document.Status


def bal(kind, party=None):
    return ledger.account_balance(ledger.system_account(kind), party=party)


class BillingBase(TestCase):
    def setUp(self):
        setup_company()
        self.user = User.objects.create_user("acc", password="x")
        self.cv = priced_test("CV", "Cyclic Voltammetry", industry=1000, academy=600)
        self.uv = priced_test("UVVIS", "UV-Vis", industry=850)  # no academy price: industry applies
        self.party, self.contact = factories.customer("Demo University")
        self.party.billing_state, self.party.customer_category = "Tamil Nadu", Party.CustomerCategory.ACADEMY
        self.party.save()
        self.bank = ledger.system_account(Account.Kind.BANK)
        self.today = timezone.localdate()
        self.fy = FinancialYear.for_date(self.today).code

    def invoice(self, tests=None, category="academy", party=None, contact=None):
        req = sample_request(party or self.party, contact or self.contact, tests or [self.cv, self.uv], category=category)
        doc = billing.from_sample_request(req, T.INVOICE, self.user)
        return billing.issue(doc, self.user), req

    def assertBooksBalance(self):
        self.assertFalse(ledger.unbalanced_vouchers().exists())


class InvoiceFromRequestTests(BillingBase):
    def test_academy_prices_intra_state_gst_and_posting(self):
        doc, req = self.invoice()
        # CV academy 600 + UV-Vis 850 (no academy price) = 1450; 9% = 130.50 each; 1711.00
        self.assertEqual([l.rate for l in doc.lines.all()], [D("600.00"), D("850.00")])
        self.assertEqual((doc.taxable, doc.cgst, doc.sgst, doc.igst, doc.total), (D("1450.00"), D("130.50"), D("130.50"), D("0.00"), D("1711.00")))
        self.assertEqual(doc.number, f"SVY/{self.fy}/0001")
        self.assertEqual(doc.status, S.ISSUED)
        self.assertEqual(doc.balance_due, D("1711.00"))
        self.assertEqual(doc.place_of_supply, "33")
        self.assertIn(req.samples.first().sample_code, doc.lines.first().description)
        self.assertEqual(bal("debtors", self.party), D("1711.00"))
        self.assertEqual(bal("income"), D("-1450.00"))
        self.assertEqual(bal("output_cgst"), D("-130.50"))
        self.assertEqual(ledger.party_balance(self.party), D("1711.00"))
        self.assertBooksBalance()

    def test_industry_customer_in_other_state_pays_igst(self):
        party, contact = factories.customer("Karnataka Industries", mobile="9876500002")
        party.gst_registered, party.gst_number, party.customer_category = True, KARNATAKA_GSTIN, Party.CustomerCategory.INDUSTRY
        party.save()
        self.assertEqual(party.state_code, "29")
        doc, _ = self.invoice(category="industry", party=party, contact=contact)
        self.assertTrue(doc.is_interstate)
        self.assertEqual((doc.taxable, doc.igst, doc.cgst, doc.total), (D("1850.00"), D("333.00"), D("0.00"), D("2183.00")))
        self.assertEqual(bal("output_igst"), D("-333.00"))

    def test_one_line_per_analysis_per_sample(self):
        req = sample_request(self.party, self.contact, [self.cv], category="academy", samples=3)
        doc = billing.from_sample_request(req, T.INVOICE, self.user)
        self.assertEqual(doc.lines.count(), 3)
        self.assertEqual(doc.taxable, D("1800.00"))

    def test_analysis_is_never_billed_twice(self):
        doc, req = self.invoice()
        with self.assertRaises(billing.BillingError):
            billing.from_sample_request(req, T.INVOICE, self.user)
        job = doc.lines.first().test_job
        dup = billing.create_draft(T.INVOICE, self.party, user=self.user, lines=[
            billing.LineData("again", D("1"), D("600"), D("18"), item=self.cv.item, test_job=job)])
        with self.assertRaises(billing.BillingError):
            billing.issue(dup, self.user)
        dup.refresh_from_db()
        self.assertEqual(dup.status, S.DRAFT)
        self.assertIsNone(dup.number)

    def test_proforma_does_not_block_invoicing(self):
        req = sample_request(self.party, self.contact, [self.cv], category="academy")
        billing.issue(billing.from_sample_request(req, T.PROFORMA, self.user), self.user)
        billing.issue(billing.from_sample_request(req, T.INVOICE, self.user), self.user)
        self.assertEqual(Voucher.objects.filter(voucher_type=Voucher.Type.INVOICE).count(), 1)


class NumberingAndLifecycleTests(BillingBase):
    def test_drafts_have_no_number_and_numbers_are_gap_free(self):
        draft = billing.create_draft(T.INVOICE, self.party, user=self.user, lines=[billing.LineData("x", D("1"), D("100"), D("18"))])
        self.assertIsNone(draft.number)
        billing.discard_draft(draft, self.user)
        first, _ = self.invoice([self.cv])
        second, _ = self.invoice([self.uv])
        self.assertEqual([first.number, second.number], [f"SVY/{self.fy}/0001", f"SVY/{self.fy}/0002"])

    def test_series_per_document_type(self):
        q = billing.issue(billing.create_draft(T.QUOTATION, self.party, user=self.user, lines=[billing.LineData("x", D("1"), D("100"), D("18"))]), self.user)
        p = billing.issue(billing.create_draft(T.PROFORMA, self.party, user=self.user, lines=[billing.LineData("x", D("1"), D("100"), D("18"))]), self.user)
        self.assertEqual((q.number, p.number), (f"QT/{self.fy}/0001", f"PI/{self.fy}/0001"))
        self.assertIsNotNone(q.valid_until)
        self.assertFalse(Voucher.objects.exists())  # quotations and proformas never post

    def test_quotation_to_proforma_to_invoice(self):
        q = billing.issue(billing.create_draft(T.QUOTATION, self.party, user=self.user, bill_discount=D("100"),
                                               lines=[billing.LineData("CV", D("2"), D("600"), D("18"), item=self.cv.item)]), self.user)
        p = billing.issue(billing.convert(q, T.PROFORMA, self.user), self.user)
        q.refresh_from_db()
        self.assertEqual(q.status, S.CONVERTED)
        i = billing.issue(billing.convert(p, T.INVOICE, self.user), self.user)
        self.assertEqual((i.converted_from, i.converted_from.converted_from), (p, q))
        self.assertEqual(i.total, q.total)
        self.assertEqual(i.taxable, D("1100.00"))
        with self.assertRaises(billing.BillingError):
            billing.convert(i, T.PROFORMA, self.user)

    def test_issued_documents_cannot_be_edited(self):
        doc, _ = self.invoice()
        with self.assertRaises(billing.BillingError):
            billing.set_lines(doc, [billing.LineData("x", D("1"), D("1"), D("18"))])

    def test_cancel_keeps_number_reverses_ledger_and_frees_the_analysis(self):
        doc, req = self.invoice()
        billing.cancel(doc, "Wrong customer", self.user)
        doc.refresh_from_db()
        self.assertEqual((doc.status, doc.number, doc.balance_due), (S.CANCELLED, f"SVY/{self.fy}/0001", D("0.00")))
        self.assertEqual(ledger.party_balance(self.party), D("0.00"))
        self.assertEqual(bal("income"), D("0.00"))
        again = billing.issue(billing.from_sample_request(req, T.INVOICE, self.user), self.user)
        self.assertEqual(again.number, f"SVY/{self.fy}/0002")
        self.assertBooksBalance()

    def test_cancel_needs_reason(self):
        doc, _ = self.invoice()
        with self.assertRaises(billing.BillingError):
            billing.cancel(doc, " ", self.user)

    def test_company_gstin_needed_for_tax_invoice(self):
        setup_company(gstin="")
        draft = billing.create_draft(T.INVOICE, self.party, user=self.user, lines=[billing.LineData("x", D("1"), D("100"), D("18"))])
        with self.assertRaises(billing.BillingError):
            billing.issue(draft, self.user)

    def test_unregistered_company_issues_bill_of_supply(self):
        setup_company(gst_type=CompanyProfile.GstType.UNREGISTERED)
        doc, _ = self.invoice([self.cv])
        self.assertFalse(doc.tax_applicable)
        self.assertEqual((doc.tax, doc.total, doc.title), (D("0.00"), D("600.00"), "Bill of supply"))

    def test_locked_period_blocks_issue_and_cancel(self):
        doc, _ = self.invoice([self.cv])
        fy = FinancialYear.for_date(self.today)
        fy.locked_until = self.today
        fy.save()
        with self.assertRaises(billing.BillingError):
            billing.cancel(doc, "late", self.user)
        draft = billing.create_draft(T.INVOICE, self.party, user=self.user, lines=[billing.LineData("x", D("1"), D("100"), D("18"))])
        with self.assertRaises(billing.BillingError):
            billing.issue(draft, self.user)


class PaymentTests(BillingBase):
    def pay(self, amount, allocations=(), tds=0, **kw):
        return billing.record_payment(self.party, date=self.today, mode=Payment.Mode.UPI, account=self.bank, amount=D(str(amount)),
                                      tds_amount=D(str(tds)), allocations=allocations, user=self.user, **kw)

    def test_full_payment(self):
        doc, _ = self.invoice()
        receipt = self.pay(1711, [(doc, D("1711"))], reference="UPI-1")
        doc.refresh_from_db()
        self.assertEqual((doc.status, doc.amount_paid, doc.balance_due), (S.PAID, D("1711.00"), D("0.00")))
        self.assertEqual(receipt.number, f"RC/{self.fy}/0001")
        self.assertEqual(bal("bank"), D("1711.00"))
        self.assertEqual(ledger.party_balance(self.party), D("0.00"))
        self.assertBooksBalance()

    def test_partial_payment_with_tds(self):
        doc, _ = self.invoice()      # 1711
        self.pay(1000, [(doc, D("1100"))], tds=100)
        doc.refresh_from_db()
        self.assertEqual((doc.status, doc.balance_due), (S.PARTLY_PAID, D("611.00")))
        self.assertEqual(bal("tds_receivable"), D("100.00"))
        self.assertEqual(bal("bank"), D("1000.00"))
        self.assertEqual(ledger.party_balance(self.party), D("611.00"))

    def test_split_payment_over_two_invoices(self):
        a, _ = self.invoice([self.cv])   # 600 + 108 = 708
        b, _ = self.invoice([self.uv])   # 850 + 153 = 1003
        self.pay(1711, [(a, D("708")), (b, D("1003"))])
        a.refresh_from_db(); b.refresh_from_db()
        self.assertEqual((a.status, b.status), (S.PAID, S.PAID))

    def test_advance_then_applied(self):
        receipt = self.pay(2000)  # paid before testing (declared on the sample form)
        self.assertEqual(ledger.party_balance(self.party), D("-2000.00"))
        self.assertEqual(billing.available_advance(self.party), D("2000.00"))
        doc, _ = self.invoice()
        billing.apply_advance(receipt, doc, D("1711"), self.user)
        doc.refresh_from_db()
        self.assertEqual(doc.status, S.PAID)
        self.assertEqual(billing.available_advance(self.party), D("289.00"))
        self.assertEqual(ledger.party_balance(self.party), D("-289.00"))
        with self.assertRaises(billing.BillingError):
            billing.apply_advance(receipt, doc, D("1"), self.user)
        self.assertBooksBalance()

    def test_over_allocation_refused(self):
        doc, _ = self.invoice()
        with self.assertRaises(billing.BillingError):
            self.pay(500, [(doc, D("600"))])
        with self.assertRaises(billing.BillingError):
            self.pay(5000, [(doc, D("1712"))])
        self.assertFalse(Payment.objects.exists())

    def test_cannot_allocate_to_another_customers_invoice(self):
        other, contact = factories.customer("Other Co", mobile="9876500003")
        doc, _ = self.invoice(party=other, contact=contact)
        with self.assertRaises(billing.BillingError):
            self.pay(1711, [(doc, D("1711"))])

    def test_cancel_payment_reopens_invoice(self):
        doc, _ = self.invoice()
        receipt = self.pay(1711, [(doc, D("1711"))])
        with self.assertRaises(billing.BillingError):
            billing.cancel(doc, "x", self.user)  # receipts first
        billing.cancel_payment(receipt, "Bounced", self.user)
        doc.refresh_from_db()
        self.assertEqual((doc.status, doc.balance_due), (S.ISSUED, D("1711.00")))
        self.assertEqual(bal("bank"), D("0.00"))
        self.assertBooksBalance()

    def test_cancelling_an_applied_advance_reverses_the_adjustment(self):
        receipt = self.pay(1711)
        doc, _ = self.invoice()
        billing.apply_advance(receipt, doc, D("1711"), self.user)
        billing.cancel_payment(receipt, "Duplicate", self.user)
        doc.refresh_from_db()
        self.assertEqual(doc.status, S.ISSUED)
        self.assertEqual(ledger.party_balance(self.party), D("1711.00"))
        self.assertBooksBalance()

    def test_request_payment_badge(self):
        doc, req = self.invoice()
        self.assertEqual(billing.payment_status_for_request(req), "invoiced")
        self.pay(1711, [(doc, D("1711"))])
        self.assertEqual(billing.payment_status_for_request(req), "paid")


class CreditNoteTests(BillingBase):
    def test_partial_credit_note_reverses_tax(self):
        doc, _ = self.invoice()  # 1711: CV 600, UV 850
        cv_line = doc.lines.get(rate=D("600"))
        cn = billing.credit_note_for(doc, [billing.LineData(cv_line.description, D("1"), D("600"), D("18"), item=self.cv.item)],
                                     reason="CV not performed", user=self.user)
        cn = billing.issue(cn, self.user)
        self.assertEqual((cn.number, cn.total, cn.cgst), (f"CN/{self.fy}/0001", D("708.00"), D("54.00")))
        doc.refresh_from_db()
        self.assertEqual((doc.amount_credited, doc.balance_due, doc.status), (D("708.00"), D("1003.00"), S.PARTLY_PAID))
        self.assertEqual(bal("output_cgst"), D("-76.50"))   # 130.50 - 54.00
        self.assertEqual(ledger.party_balance(self.party), D("1003.00"))
        self.assertBooksBalance()

    def test_credit_note_keeps_invoice_tax_position_and_limit(self):
        party, contact = factories.customer("KA Co", mobile="9876500004")
        party.gst_registered, party.gst_number = True, KARNATAKA_GSTIN
        party.save()
        doc, _ = self.invoice(party=party, contact=contact, category="industry")  # 2183 IGST
        too_much = billing.credit_note_for(doc, [billing.LineData("all", D("1"), D("2000"), D("18"))], reason="x", user=self.user)
        self.assertTrue(too_much.is_interstate)
        with self.assertRaises(billing.BillingError):
            billing.issue(too_much, self.user)

    def test_cancel_credit_note_restores_invoice(self):
        doc, _ = self.invoice([self.cv])  # 708
        cn = billing.issue(billing.credit_note_for(doc, billing.lines_of(doc), reason="x", user=self.user), self.user)
        doc.refresh_from_db()
        self.assertEqual(doc.status, S.PAID)
        with self.assertRaises(billing.BillingError):
            billing.cancel(doc, "x", self.user)  # credit note first
        billing.cancel(cn, "issued by mistake", self.user)
        doc.refresh_from_db()
        self.assertEqual((doc.status, doc.balance_due), (S.ISSUED, D("708.00")))
        self.assertBooksBalance()


class BooksAlwaysBalanceTests(BillingBase):
    def test_every_posted_voucher_balances_after_a_busy_month(self):
        """Fails if ANY voucher in the ledger is unbalanced (PLAN.md §12.5)."""
        a, _ = self.invoice()
        b, _ = self.invoice([self.uv])
        advance = billing.record_payment(self.party, date=self.today, mode="bank", account=self.bank, amount=D("500"), user=self.user)
        billing.record_payment(self.party, date=self.today, mode="upi", account=self.bank, amount=D("1500"), tds_amount=D("211"),
                               allocations=[(a, D("1711"))], user=self.user)
        billing.apply_advance(advance, b, D("500"), self.user)
        billing.issue(billing.credit_note_for(b, [billing.LineData("part", D("1"), D("100"), D("18"))], reason="x", user=self.user), self.user)
        c, _ = self.invoice([self.cv])
        billing.cancel(c, "duplicate", self.user)
        self.assertBooksBalance()
        trial = [(ledger.account_balance(acct)) for acct in Account.objects.all()]
        self.assertEqual(sum(trial), D("0.00"))
        # Party owes: b 1003 - 500 advance - 118 credit = 385
        self.assertEqual(ledger.party_balance(self.party), D("385.00"))
        b.refresh_from_db()
        self.assertEqual(b.balance_due, D("385.00"))
        self.assertEqual(Line.objects.filter(bills_job=True).count(), 3)


class RequestAdvanceTests(BillingBase):
    def test_payment_verified_before_invoice_is_applied_on_issue(self):
        req = sample_request(self.party, self.contact, [self.cv], category="academy")  # 600 + 18% = 708
        payment = billing.record_payment(self.party, date=self.today, mode="upi", account=self.bank, amount=D("500"),
                                         sample_request=req, user=self.user)
        self.assertEqual(bal("advances", self.party), D("-500.00"))
        doc = billing.issue(billing.from_sample_request(req, T.INVOICE, self.user), self.user)
        self.assertEqual((doc.status, doc.amount_paid, doc.balance_due), (S.PARTLY_PAID, D("500.00"), D("208.00")))
        self.assertEqual(payment.allocations.get().document, doc)
        self.assertEqual(bal("advances", self.party), D("0.00"))
        self.assertEqual(bal("debtors", self.party), D("208.00"))
        self.assertBooksBalance()

    def test_advance_larger_than_invoice_leaves_the_rest(self):
        req = sample_request(self.party, self.contact, [self.cv], category="academy")
        payment = billing.record_payment(self.party, date=self.today, mode="upi", account=self.bank, amount=D("1000"),
                                         sample_request=req, user=self.user)
        doc = billing.issue(billing.from_sample_request(req, T.INVOICE, self.user), self.user)
        self.assertEqual(doc.status, S.PAID)
        payment.refresh_from_db()
        self.assertEqual(payment.unallocated, D("292.00"))
        self.assertBooksBalance()
