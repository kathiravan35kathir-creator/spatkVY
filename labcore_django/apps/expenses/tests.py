"""Expenses and other income: GST and ITC, postings, cancellation, categories, screens and permissions."""
from decimal import Decimal as D

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import ACCOUNTS, LAB_STAFF, OWNER
from apps.billing.testing import KARNATAKA_GSTIN, gstin, setup_company
from apps.core.testing import login_verified, make_staff
from apps.ledger import services as ledger
from apps.ledger.models import Account
from apps.purchases.services import itc_summary

from . import services
from .models import Category, Expense
from .services import ExpenseError

K = Category.Kind
TN_GSTIN = gstin("33AAACT9876Q1Z")


class ExpenseScenario(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_company()
        services.ensure_default_categories()
        cls.owner = make_staff(OWNER, "owner")
        cls.cash = Account.objects.get(kind=Account.Kind.CASH, is_system=True)
        cls.bank = Account.objects.get(kind=Account.Kind.BANK, is_system=True)
        cls.rent = Category.objects.get(name="Rent")
        cls.power = Category.objects.get(name="Electricity and water")
        cls.interest = Category.objects.get(name="Interest received")

    def spend(self, category=None, amount="1000", **kw):
        kw.setdefault("account", self.cash)
        return services.record(K.EXPENSE, category=category or self.power, date=timezone.localdate(), amount=D(amount), user=self.owner, **kw)


class PostingTests(ExpenseScenario):
    def test_default_categories_have_their_own_accounts(self):
        self.assertTrue(Category.objects.filter(kind=K.EXPENSE).count() >= 10)
        self.assertEqual(self.rent.account.group, Account.Group.EXPENSE)
        self.assertEqual(self.interest.account.group, Account.Group.INCOME)
        services.ensure_default_categories()  # running again adds nothing
        self.assertEqual(Category.objects.filter(name="Rent").count(), 1)

    def test_plain_expense_moves_cash_to_category(self):
        entry = self.spend(amount="1500", payee_name="TNEB")
        self.assertTrue(entry.number.startswith("EX/"))
        self.assertEqual((entry.taxable, entry.tax, entry.total), (D("1500.00"), D("0.00"), D("1500.00")))
        self.assertEqual(ledger.account_balance(self.power.account), D("1500.00"))
        self.assertEqual(ledger.account_balance(self.cash), D("-1500.00"))
        self.assertFalse(ledger.unbalanced_vouchers().exists())

    def test_gst_expense_inclusive_claims_itc(self):
        entry = self.spend(self.rent, "11800", account=self.bank, mode="bank", gst_rate=D("18"), amount_includes_tax=True,
                           supplier_gstin=TN_GSTIN)
        self.assertEqual((entry.taxable, entry.cgst, entry.sgst, entry.total), (D("10000.00"), D("900.00"), D("900.00"), D("11800.00")))
        self.assertEqual(ledger.account_balance(self.rent.account), D("10000.00"))
        self.assertEqual(ledger.account_balance(ledger.system_account(Account.Kind.INPUT_CGST)), D("900.00"))
        self.assertEqual(itc_summary(entry.date, entry.date)["total"], D("1800.00"))

    def test_other_state_gst_is_igst_and_without_itc_is_cost(self):
        entry = self.spend(self.rent, "1000", account=self.bank, mode="bank", gst_rate=D("18"), supplier_gstin=KARNATAKA_GSTIN,
                           itc_eligible=False)
        self.assertEqual((entry.igst, entry.total, entry.itc), (D("180.00"), D("1180.00"), D("0.00")))
        self.assertEqual(ledger.account_balance(self.rent.account), D("1180.00"))
        self.assertEqual(itc_summary(entry.date, entry.date)["total"], D("0.00"))

    def test_gst_needs_supplier_gstin(self):
        with self.assertRaisesMessage(ExpenseError, "GSTIN"):
            self.spend(self.rent, gst_rate=D("18"))

    def test_other_income_never_has_gst(self):
        entry = services.record(K.INCOME, category=self.interest, date=timezone.localdate(), amount=D("250"), account=self.bank,
                                mode="bank", gst_rate=D("18"), supplier_gstin=TN_GSTIN, user=self.owner)
        self.assertTrue(entry.number.startswith("OI/"))
        self.assertEqual((entry.tax, entry.total), (D("0.00"), D("250.00")))
        self.assertEqual(ledger.account_balance(self.interest.account), D("-250.00"))
        self.assertEqual(ledger.account_balance(self.bank), D("250.00"))

    def test_wrong_kind_category_or_cash_from_bank_refused(self):
        with self.assertRaises(ExpenseError):
            self.spend(self.interest)
        with self.assertRaisesMessage(ExpenseError, "cash account"):
            self.spend(account=self.bank, mode="cash")
        with self.assertRaises(ExpenseError):
            self.spend(amount="0")

    def test_cancel_reverses_and_keeps_number(self):
        entry = self.spend(self.rent, "11800", account=self.bank, mode="bank", gst_rate=D("18"), amount_includes_tax=True,
                           supplier_gstin=TN_GSTIN)
        services.cancel(entry, "Entered twice", self.owner)
        entry.refresh_from_db()
        self.assertEqual(entry.status, Expense.Status.CANCELLED)
        self.assertEqual(ledger.account_balance(self.rent.account), D("0.00"))
        self.assertEqual(ledger.account_balance(self.bank), D("0.00"))
        self.assertEqual(itc_summary(entry.date, entry.date)["total"], D("0.00"))
        with self.assertRaises(ExpenseError):
            services.cancel(entry, "again", self.owner)
        self.assertFalse(ledger.unbalanced_vouchers().exists())

    def test_new_category_gets_next_free_account(self):
        cat = services.create_category(K.EXPENSE, "  Generator   diesel ", gst_rate=D("18"))
        self.assertEqual(cat.name, "Generator diesel")
        self.assertTrue("5100" <= cat.account.code <= "5999")
        with self.assertRaises(ExpenseError):
            services.create_category(K.EXPENSE, "generator diesel")

    def test_locked_period(self):
        from apps.ledger.models import FinancialYear
        day = timezone.localdate()
        fy = FinancialYear.for_date(day)
        fy.locked_until = day
        fy.save()
        with self.assertRaisesMessage(ExpenseError, "locked"):
            self.spend()


class ScreenTests(ExpenseScenario):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.acc = make_staff(ACCOUNTS, "acc")
        cls.tech = make_staff(LAB_STAFF, "tech")

    def setUp(self):
        login_verified(self.client, self.acc)

    def form(self, **extra):
        return {"date": timezone.localdate().isoformat(), "category": str(self.rent.pk), "amount": "11800", "party": "", "payee_name": "Landlord",
                "description": "December rent", "mode": "bank", "account": str(self.bank.pk), "reference": "UTR9", "bill_no": "R-12",
                "gst_rate": "18", "amount_includes_tax": "on", "supplier_gstin": TN_GSTIN, "itc_eligible": "on", "notes": "", "action": "save", **extra}

    def test_record_expense_from_screen(self):
        response = self.client.post(reverse("expenses:new", args=["expenses"]), self.form())
        entry = Expense.objects.get()
        self.assertRedirects(response, entry.get_absolute_url())
        self.assertEqual((entry.total, entry.itc), (D("11800.00"), D("1800.00")))
        self.assertContains(self.client.get(entry.get_absolute_url()), "Input CGST")
        listing = self.client.get(reverse("expenses:list", args=["expenses"]))
        self.assertContains(listing, entry.number)
        self.assertContains(listing, "Rent")
        self.assertEqual(self.client.get(reverse("expenses:list", args=["expenses"]), {"export": "xlsx"}).status_code, 200)
        self.assertRedirects(self.client.get(reverse("expenses:index")), reverse("expenses:list", args=["expenses"]))

    def test_save_and_add_another_and_errors(self):
        response = self.client.post(reverse("expenses:new", args=["expenses"]), self.form(action="another"))
        self.assertRedirects(response, reverse("expenses:new", args=["expenses"]))
        bad = self.client.post(reverse("expenses:new", args=["expenses"]), self.form(supplier_gstin=""))
        self.assertContains(bad, "GSTIN")
        self.assertEqual(Expense.objects.count(), 1)

    def test_other_income_screen_and_categories(self):
        data = {"date": timezone.localdate().isoformat(), "category": str(self.interest.pk), "amount": "99", "party": "", "payee_name": "Bank",
                "description": "", "mode": "bank", "account": str(self.bank.pk), "reference": "", "notes": "", "action": "save"}
        self.client.post(reverse("expenses:new", args=["income"]), data)
        self.assertEqual(Expense.objects.get().kind, K.INCOME)
        response = self.client.post(reverse("expenses:categories"), {"form": "add", "kind": "expense", "name": "Canteen", "default_gst_rate": "5"})
        self.assertRedirects(response, reverse("expenses:categories"))
        cat = Category.objects.get(name="Canteen")
        self.client.post(reverse("expenses:categories"), {"form": "toggle", "category": str(cat.pk)})
        self.assertFalse(Category.objects.get(pk=cat.pk).is_active)
        self.assertNotContains(self.client.get(reverse("expenses:new", args=["expenses"])), ">Canteen</option>")

    def test_lab_staff_cannot_see_expenses(self):
        login_verified(self.client, self.tech)
        entry = self.spend()
        for url in [reverse("expenses:list", args=["expenses"]), reverse("expenses:new", args=["expenses"]), entry.get_absolute_url(),
                    reverse("expenses:categories")]:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post(reverse("expenses:cancel", args=[entry.pk]), {"reason": "x"}).status_code, 403)

    def test_unknown_list_slug_is_404(self):
        self.assertEqual(self.client.get("/expenses/nonsense/").status_code, 404)
