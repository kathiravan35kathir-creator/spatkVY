"""Purchases: GST on supplier bills, postings, ITC, returns, Payment-Out, cancellation, screens and permissions."""
import datetime
from decimal import Decimal as D

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import ACCOUNTS, LAB_STAFF, OWNER
from apps.billing.testing import KARNATAKA_GSTIN, gstin, setup_company
from apps.core.testing import login_verified, make_staff
from apps.ledger import services as ledger
from apps.ledger.models import Account, Voucher
from apps.parties.models import Party

from . import services
from .models import Bill, SupplierPayment
from .services import LineData, PurchaseError

T, S = Bill.Type, Bill.Status
TN_SUPPLIER_GSTIN = gstin("33AAACT9876Q1Z")


def supplier(name, gst="", state="33"):
    return Party.objects.create(party_name=name, party_type=Party.PartyType.SUPPLIER, phone_number="9876543210",
                                gst_registered=bool(gst), gst_number=gst, state_code=state)


def balance(kind, party=None):
    return ledger.account_balance(ledger.system_account(kind), party=party)


def line(desc="Acetone 1 L", qty="2", rate="500", gst="18"):
    return LineData(description=desc, qty=D(qty), rate=D(rate), gst_rate=D(gst), sac_hsn="2914")


class PurchaseScenario(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_company()
        cls.owner = make_staff(OWNER, "owner")
        cls.local = supplier("Chennai Chemicals", TN_SUPPLIER_GSTIN)
        cls.outside = supplier("Bangalore Glass", KARNATAKA_GSTIN, state="29")
        cls.unreg = supplier("Local Repairs")
        cls.bank = Account.objects.get(kind=Account.Kind.BANK, is_system=True)

    def bill(self, who=None, lines=None, number="INV-1", **kw):
        return services.create_draft(who or self.local, user=self.owner, lines=lines or [line()], supplier_invoice_no=number, **kw)


class BillPostingTests(PurchaseScenario):
    def test_same_state_bill_posts_input_cgst_sgst_and_creditor(self):
        bill = services.post(self.bill(), self.owner)
        self.assertEqual((bill.taxable, bill.cgst, bill.sgst, bill.igst, bill.total), (D("1000.00"), D("90.00"), D("90.00"), D("0.00"), D("1180.00")))
        self.assertTrue(bill.number.startswith("PB/"))
        self.assertEqual((bill.status, bill.balance_due), (S.POSTED, D("1180.00")))
        self.assertEqual(balance(Account.Kind.PURCHASES), D("1000.00"))
        self.assertEqual(balance(Account.Kind.INPUT_CGST), D("90.00"))
        self.assertEqual(balance(Account.Kind.CREDITORS, self.local), D("-1180.00"))
        self.assertEqual(services.supplier_balance(self.local), D("1180.00"))
        self.assertFalse(ledger.unbalanced_vouchers().exists())
        self.assertEqual(bill.voucher.voucher_type, Voucher.Type.PURCHASE)

    def test_other_state_bill_is_igst(self):
        bill = services.post(self.bill(self.outside), self.owner)
        self.assertTrue(bill.is_interstate)
        self.assertEqual((bill.cgst, bill.igst, bill.total), (D("0.00"), D("180.00"), D("1180.00")))
        self.assertEqual(balance(Account.Kind.INPUT_IGST), D("180.00"))

    def test_unregistered_supplier_charges_no_gst_and_no_itc(self):
        bill = services.post(self.bill(self.unreg), self.owner)
        self.assertEqual((bill.tax, bill.total, bill.itc_eligible), (D("0.00"), D("1000.00"), False))

    def test_itc_not_claimed_puts_tax_into_cost(self):
        bill = services.post(self.bill(itc_eligible=False), self.owner)
        self.assertEqual(bill.itc, D("0.00"))
        self.assertEqual(balance(Account.Kind.PURCHASES), D("1180.00"))
        self.assertEqual(balance(Account.Kind.INPUT_CGST), D("0.00"))

    def test_reverse_charge_supplier_is_paid_value_and_we_owe_the_tax(self):
        bill = services.post(self.bill(self.unreg, reverse_charge=True), self.owner)
        self.assertEqual((bill.cgst, bill.sgst, bill.total), (D("90.00"), D("90.00"), D("1000.00")))
        self.assertEqual(balance(Account.Kind.CREDITORS, self.unreg), D("-1000.00"))
        self.assertEqual(balance(Account.Kind.RCM_PAYABLE), D("-180.00"))
        self.assertEqual(balance(Account.Kind.INPUT_CGST), D("90.00"))
        itc = services.itc_summary(bill.date, bill.date)
        self.assertEqual((itc["rcm_cgst"], itc["cgst"], itc["total"]), (D("90.00"), D("0.00"), D("180.00")))

    def test_rounding_goes_to_round_off(self):
        bill = services.post(self.bill(lines=[line(qty="1", rate="99.99", gst="18")]), self.owner)
        self.assertEqual((bill.total, bill.round_off), (D("118.00"), D("0.01")))
        self.assertFalse(ledger.unbalanced_vouchers().exists())

    def test_supplier_bill_number_required_and_unique(self):
        with self.assertRaisesMessage(PurchaseError, "supplier's bill number"):
            services.post(self.bill(number=""), self.owner)
        services.post(self.bill(number="A-7"), self.owner)
        with self.assertRaisesMessage(PurchaseError, "already entered"):
            services.post(self.bill(number="A-7"), self.owner)
        services.post(self.bill(self.outside, number="A-7"), self.owner)  # other supplier: fine

    def test_drafts_change_posted_do_not(self):
        bill = self.bill()
        services.set_lines(bill, [line(qty="1")], user=self.owner)
        self.assertEqual(Bill.objects.get(pk=bill.pk).taxable, D("500.00"))
        services.post(bill, self.owner)
        with self.assertRaises(PurchaseError):
            services.set_lines(Bill.objects.get(pk=bill.pk), [line()], user=self.owner)
        with self.assertRaises(PurchaseError):
            services.discard_draft(Bill.objects.get(pk=bill.pk), self.owner)


class ReturnTests(PurchaseScenario):
    def test_return_lowers_balance_and_itc(self):
        bill = services.post(self.bill(), self.owner)
        ret = services.return_for(bill, user=self.owner)
        services.set_lines(ret, [line(qty="1")], user=self.owner)
        ret = services.post(ret, self.owner)
        self.assertTrue(ret.number.startswith("DN/"))
        bill.refresh_from_db()
        self.assertEqual((bill.amount_returned, bill.balance_due, bill.status), (D("590.00"), D("590.00"), S.PARTLY_PAID))
        self.assertEqual(balance(Account.Kind.INPUT_CGST), D("45.00"))
        self.assertEqual(services.itc_summary(bill.date, bill.date)["total"], D("90.00"))
        self.assertFalse(ledger.unbalanced_vouchers().exists())

    def test_return_cannot_exceed_bill(self):
        bill = services.post(self.bill(), self.owner)
        ret = services.return_for(bill, user=self.owner)
        services.set_lines(ret, [line(qty="3")], user=self.owner)
        with self.assertRaisesMessage(PurchaseError, "more than what is left"):
            services.post(ret, self.owner)

    def test_cancel_return_restores_bill(self):
        bill = services.post(self.bill(), self.owner)
        ret = services.post(services.return_for(bill, user=self.owner), self.owner)
        self.assertEqual(Bill.objects.get(pk=bill.pk).status, S.PAID)
        with self.assertRaisesMessage(PurchaseError, "returns recorded"):
            services.cancel(Bill.objects.get(pk=bill.pk), "wrong", self.owner)
        services.cancel(ret, "Supplier refused the return", self.owner)
        bill.refresh_from_db()
        self.assertEqual((bill.amount_returned, bill.balance_due, bill.status), (D("0.00"), D("1180.00"), S.POSTED))


class PaymentOutTests(PurchaseScenario):
    def test_payment_with_tds_settles_bill(self):
        bill = services.post(self.bill(), self.owner)
        payment = services.record_payment(self.local, date=timezone.localdate(), mode="bank", account=self.bank, amount=D("1080"),
                                          tds_amount=D("100"), allocations=[(bill, D("1180"))], user=self.owner)
        self.assertTrue(payment.number.startswith("PY/"))
        bill.refresh_from_db()
        self.assertEqual((bill.status, bill.balance_due), (S.PAID, D("0.00")))
        self.assertEqual(balance(Account.Kind.CREDITORS, self.local), D("0.00"))
        self.assertEqual(balance(Account.Kind.TDS_PAYABLE), D("-100.00"))
        self.assertEqual(ledger.account_balance(self.bank), D("-1080.00"))
        self.assertFalse(ledger.unbalanced_vouchers().exists())

    def test_advance_then_apply(self):
        payment = services.record_payment(self.local, date=timezone.localdate(), mode="upi", account=self.bank, amount=D("500"), user=self.owner)
        self.assertEqual(payment.unallocated, D("500.00"))
        self.assertEqual(services.supplier_balance(self.local), D("-500.00"))
        bill = services.post(self.bill(), self.owner)
        services.apply_advance(payment, bill, D("500"), self.owner)
        bill.refresh_from_db()
        self.assertEqual((bill.status, bill.balance_due), (S.PARTLY_PAID, D("680.00")))
        self.assertEqual(services.supplier_balance(self.local), D("680.00"))
        with self.assertRaises(PurchaseError):
            services.apply_advance(payment, bill, D("1"), self.owner)

    def test_overpaying_a_bill_is_refused(self):
        bill = services.post(self.bill(), self.owner)
        with self.assertRaisesMessage(PurchaseError, "more than the balance"):
            services.record_payment(self.local, date=timezone.localdate(), mode="bank", account=self.bank, amount=D("5000"),
                                    allocations=[(bill, D("2000"))], user=self.owner)
        other = services.post(self.bill(self.outside, number="X"), self.owner)
        with self.assertRaisesMessage(PurchaseError, "not an open bill"):
            services.record_payment(self.local, date=timezone.localdate(), mode="bank", account=self.bank, amount=D("100"),
                                    allocations=[(other, D("100"))], user=self.owner)

    def test_cancel_payment_reopens_bill_then_bill_can_be_cancelled(self):
        bill = services.post(self.bill(), self.owner)
        payment = services.record_payment(self.local, date=timezone.localdate(), mode="bank", account=self.bank, amount=D("1180"),
                                          allocations=[(bill, D("1180"))], user=self.owner)
        with self.assertRaisesMessage(PurchaseError, "Cancel the payments"):
            services.cancel(Bill.objects.get(pk=bill.pk), "wrong supplier", self.owner)
        services.cancel_payment(payment, "Cheque bounced", self.owner)
        bill.refresh_from_db()
        self.assertEqual((bill.status, bill.balance_due), (S.POSTED, D("1180.00")))
        services.cancel(bill, "Entered twice", self.owner)
        bill.refresh_from_db()
        self.assertEqual((bill.status, bill.balance_due), (S.CANCELLED, D("0.00")))
        self.assertEqual(balance(Account.Kind.CREDITORS, self.local), D("0.00"))
        self.assertEqual(balance(Account.Kind.INPUT_CGST), D("0.00"))
        self.assertTrue(Bill.objects.filter(pk=bill.pk, number__startswith="PB/").exists())  # number kept, nothing deleted
        self.assertFalse(ledger.unbalanced_vouchers().exists())
        # The supplier's bill number may be entered again once the first entry is cancelled.
        services.post(self.bill(), self.owner)

    def test_locked_period_refuses_posting(self):
        from apps.ledger.models import FinancialYear
        day = timezone.localdate()
        fy = FinancialYear.for_date(day)
        fy.locked_until = day
        fy.save()
        with self.assertRaisesMessage(PurchaseError, "locked"):
            services.post(self.bill(date=day), self.owner)


def editor_post(supplier_party, lines, action="draft", **header):
    data = {"supplier": str(supplier_party.pk), "supplier_invoice_no": "S-1", "date": timezone.localdate().isoformat(), "due_date": "",
            "notes": "", "bill_discount": "", "itc_eligible": "on", "action": action, "lines-TOTAL_FORMS": str(len(lines)),
            "lines-INITIAL_FORMS": "0", "lines-MIN_NUM_FORMS": "1", "lines-MAX_NUM_FORMS": "1000", **header}
    for i, (desc, qty, rate, gst) in enumerate(lines):
        data.update({f"lines-{i}-description": desc, f"lines-{i}-qty": qty, f"lines-{i}-rate": rate, f"lines-{i}-gst_rate": gst,
                     f"lines-{i}-unit": "nos", f"lines-{i}-sac_hsn": "2914", f"lines-{i}-discount_pct": "", f"lines-{i}-item": ""})
    return data


class PurchaseScreenTests(PurchaseScenario):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.acc = make_staff(ACCOUNTS, "acc")
        cls.tech = make_staff(LAB_STAFF, "tech")

    def setUp(self):
        login_verified(self.client, self.acc)

    def test_enter_and_post_bill_then_pay(self):
        response = self.client.post(reverse("purchases:new"), editor_post(self.local, [("Acetone", "2", "500", "18")], action="post"))
        bill = Bill.objects.get()
        self.assertRedirects(response, bill.get_absolute_url())
        self.assertEqual((bill.status, bill.total), (S.POSTED, D("1180.00")))
        page = self.client.get(bill.get_absolute_url())
        self.assertContains(page, bill.number)
        self.assertContains(page, "Pay supplier")
        self.assertContains(page, "Input CGST")
        for url in [reverse("purchases:index"), reverse("purchases:list", args=["bills"]), reverse("purchases:statement", args=[self.local.pk])]:
            self.assertContains(self.client.get(url), "Chennai Chemicals")
        export = self.client.get(reverse("purchases:list", args=["bills"]), {"export": "xlsx"})
        self.assertEqual(export.status_code, 200)
        data = {"supplier": str(self.local.pk), "date": timezone.localdate().isoformat(), "mode": "bank", "account": str(self.bank.pk),
                "amount": "1180", "tds_amount": "", "reference": "UTR1", "cheque_no": "", "cheque_date": "", "notes": "",
                f"alloc-{bill.pk}": "1180"}
        response = self.client.post(reverse("purchases:payment_new"), data)
        payment = SupplierPayment.objects.get()
        self.assertRedirects(response, payment.get_absolute_url())
        self.assertEqual(Bill.objects.get(pk=bill.pk).status, S.PAID)
        self.assertContains(self.client.get(reverse("purchases:payments")), payment.number)

    def test_editor_keeps_input_on_error(self):
        response = self.client.post(reverse("purchases:new"), editor_post(self.local, [("", "", "", "18")]))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Bill.objects.exists())

    def test_draft_edit_and_return_screens(self):
        bill = services.post(self.bill(), self.owner)
        response = self.client.post(reverse("purchases:return", args=[bill.pk]))
        ret = Bill.objects.get(doc_type=T.RETURN)
        self.assertRedirects(response, reverse("purchases:edit", args=[ret.pk]))
        self.assertContains(self.client.get(reverse("purchases:edit", args=[ret.pk])), bill.number)

    def test_item_names_cannot_break_out_of_the_script_block(self):
        from apps.items.models import Item
        Item.objects.create(sku="X1", name="</script><script>alert(1)</script>")
        page = self.client.get(reverse("purchases:new")).content.decode()
        self.assertNotIn("</script><script>alert(1)", page)

    def test_lab_staff_cannot_see_purchases(self):
        login_verified(self.client, self.tech)
        bill = services.post(self.bill(), self.owner)
        for url in [reverse("purchases:index"), reverse("purchases:list", args=["bills"]), bill.get_absolute_url(),
                    reverse("purchases:payments"), reverse("purchases:new"), reverse("purchases:statement", args=[self.local.pk])]:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post(reverse("purchases:cancel", args=[bill.pk]), {"reason": "x"}).status_code, 403)

    def test_accounts_cannot_lock_but_owner_role_has_purchases(self):
        self.assertTrue(self.owner.has_perm("purchases.cancel_bill"))
        self.assertTrue(self.acc.has_perm("purchases.post_bill"))
        self.assertFalse(self.tech.has_perm("purchases.view_bill"))


class FirstSupplierTests(TestCase):
    """Client report: "bills cannot be added". With no supplier the bill form could not be saved and the only
    sign was a small field error. The page now says so and offers Add supplier, which comes back to the bill."""

    @classmethod
    def setUpTestData(cls):
        setup_company()
        cls.owner = make_staff(OWNER, "owner")

    def setUp(self):
        login_verified(self.client, self.owner)

    def test_no_supplier_notice_and_round_trip(self):
        new_bill = reverse("purchases:new")
        page = self.client.get(new_bill)
        self.assertContains(page, "No suppliers yet")
        self.assertContains(page, "?type=supplier&next=")
        form = self.client.get(reverse("parties:add") + f"?type=supplier&next={new_bill}")
        self.assertContains(form, 'name="next"')
        self.assertContains(form, 'value="supplier" selected')
        data = {"party_name": "Chennai Chemicals", "party_type": "supplier", "phone_number": "9876500777", "business_type": "other",
                "opening_balance": "0", "balance_type": "pay", "credit_limit": "0", "billing_country": "India", "is_active": "on", "next": new_bill}
        response = self.client.post(reverse("parties:add"), data)
        party = Party.objects.get(party_name="Chennai Chemicals")
        self.assertRedirects(response, f"{new_bill}?supplier={party.pk}", fetch_redirect_response=False)
        page = self.client.get(f"{new_bill}?supplier={party.pk}")
        self.assertNotContains(page, "No suppliers yet")
        self.assertContains(page, f'value="{party.pk}" selected')

    def test_next_cannot_leave_the_site(self):
        data = {"party_name": "Elsewhere", "party_type": "supplier", "phone_number": "9876500778", "business_type": "other",
                "opening_balance": "0", "balance_type": "pay", "credit_limit": "0", "billing_country": "India", "next": "https://evil.example/x"}
        response = self.client.post(reverse("parties:add"), data)
        self.assertNotIn("evil.example", response["Location"])
