"""Cash and bank: accounts, transfers, opening balances, cheque register, screens and permissions."""
from decimal import Decimal as D

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import ACCOUNTS, LAB_STAFF, OWNER
from apps.billing import services as billing
from apps.billing.testing import setup_company
from apps.core.testing import login_verified, make_staff
from apps.expenses import services as expenses
from apps.expenses.models import Category, Expense
from apps.ledger import services as ledger
from apps.ledger.models import Account
from apps.parties.models import Party
from apps.purchases import services as purchases

from . import services
from .models import ChequeStatus, OpeningBalance, Transfer
from .services import CashBankError

TODAY = timezone.localdate


def party(name, kind=Party.PartyType.CUSTOMER, **kw):
    return Party.objects.create(party_name=name, party_type=kind, phone_number="9876543210", **kw)


class Scenario(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_company()
        expenses.ensure_default_categories()
        cls.owner = make_staff(OWNER, "owner")
        cls.cash = Account.objects.get(kind=Account.Kind.CASH, is_system=True)
        cls.bank = Account.objects.get(kind=Account.Kind.BANK, is_system=True)


class TransferTests(Scenario):
    def test_deposit_moves_cash_to_bank_and_cancel_reverses(self):
        services.set_opening(date=TODAY(), amount=D("5000"), account=self.cash, user=self.owner)
        item = services.transfer(date=TODAY(), from_account=self.cash, to_account=self.bank, amount=D("3000"), user=self.owner)
        self.assertTrue(item.number.startswith("TR/"))
        self.assertEqual(item.kind_label, "Cash deposit")
        self.assertEqual((ledger.account_balance(self.cash), ledger.account_balance(self.bank)), (D("2000.00"), D("3000.00")))
        services.cancel_transfer(item, "Typed twice", self.owner)
        self.assertEqual((ledger.account_balance(self.cash), ledger.account_balance(self.bank)), (D("5000.00"), D("0.00")))
        self.assertTrue(Transfer.objects.filter(pk=item.pk, status="cancelled").exists())
        with self.assertRaises(CashBankError):
            services.cancel_transfer(item, "again", self.owner)
        self.assertFalse(ledger.unbalanced_vouchers().exists())

    def test_rejects_same_account_zero_and_non_money_accounts(self):
        for kw in [dict(from_account=self.cash, to_account=self.cash, amount=D("1")),
                   dict(from_account=self.cash, to_account=self.bank, amount=D("0")),
                   dict(from_account=self.cash, to_account=ledger.system_account(Account.Kind.DEBTORS), amount=D("1"))]:
            with self.assertRaises(CashBankError):
                services.transfer(date=TODAY(), user=self.owner, **kw)
        self.assertFalse(Transfer.objects.exists())

    def test_add_account_gets_next_free_code(self):
        a = services.add_account(Account.Kind.BANK, "HDFC current", bank_name="HDFC", account_number="1234567890", ifsc="hdfc0001234")
        b = services.add_account(Account.Kind.CASH, "Petty cash")
        self.assertEqual((a.code, a.ifsc, b.code), ("1011", "HDFC0001234", "1001"))
        self.assertIn(a, services.money_accounts())


class OpeningTests(Scenario):
    def test_account_opening_and_replacement_keeps_history(self):
        first = services.set_opening(date=TODAY(), amount=D("10000"), account=self.bank, user=self.owner)
        self.assertEqual(ledger.account_balance(self.bank), D("10000.00"))
        self.assertEqual(ledger.account_balance(ledger.system_account(Account.Kind.OPENING)), D("-10000.00"))
        services.set_opening(date=TODAY(), amount=D("2500"), side=OpeningBalance.Side.CREDIT, account=self.bank, user=self.owner)
        self.assertEqual(ledger.account_balance(self.bank), D("-2500.00"))  # overdraft
        first.refresh_from_db()
        self.assertFalse(first.is_current)
        self.assertEqual(OpeningBalance.objects.count(), 2)
        self.assertIsNone(services.set_opening(date=TODAY(), amount=D("0"), account=self.bank, user=self.owner))
        self.assertEqual(ledger.account_balance(self.bank), D("0.00"))
        self.assertFalse(OpeningBalance.objects.filter(is_current=True).exists())
        self.assertFalse(ledger.unbalanced_vouchers().exists())

    def test_party_openings_go_to_debtors_or_creditors(self):
        customer = party("Arun Agro", opening_balance=D("18500"), balance_type=Party.BalanceType.RECEIVE)
        supplier = party("Sri Chemicals", Party.PartyType.SUPPLIER, opening_balance=D("12400"), balance_type=Party.BalanceType.PAY)
        rows = {r["party"]: r for r in services.suggested_party_openings()}
        self.assertEqual(rows[customer]["side"], OpeningBalance.Side.DEBIT)
        self.assertEqual(rows[supplier]["side"], OpeningBalance.Side.CREDIT)
        services.set_opening(date=TODAY(), amount=D("18500"), side="debit", party=customer, user=self.owner)
        services.set_opening(date=TODAY(), amount=D("12400"), side="credit", party=supplier, user=self.owner)
        debtors, creditors = ledger.system_account(Account.Kind.DEBTORS), ledger.system_account(Account.Kind.CREDITORS)
        self.assertEqual(ledger.account_balance(debtors, party=customer), D("18500.00"))
        self.assertEqual(ledger.account_balance(creditors, party=supplier), D("-12400.00"))
        self.assertEqual(purchases.supplier_balance(supplier), D("12400.00"))

    def test_needs_exactly_one_target_and_money_account(self):
        with self.assertRaises(CashBankError):
            services.set_opening(date=TODAY(), amount=D("1"))
        with self.assertRaises(CashBankError):
            services.set_opening(date=TODAY(), amount=D("1"), account=ledger.system_account(Account.Kind.DEBTORS))
        with self.assertRaises(CashBankError):
            services.set_opening(date=TODAY(), amount=D("-5"), account=self.cash)


class ChequeTests(Scenario):
    def test_register_lists_cheques_and_clears(self):
        customer = party("Kaveri Labs")
        receipt = billing.record_payment(customer, date=TODAY(), mode="cheque", account=self.bank, amount=D("5000"), cheque_no="123456",
                                         user=self.owner)
        supplier = party("Bharat Scientific", Party.PartyType.SUPPLIER)
        paid = purchases.record_payment(supplier, date=TODAY(), mode="cheque", account=self.bank, amount=D("2000"), cheque_no="000777",
                                        user=self.owner)
        billing.record_payment(customer, date=TODAY(), mode="upi", account=self.bank, amount=D("10"), user=self.owner)
        items = services.cheques()
        self.assertEqual({c.number for c in items}, {"123456", "000777"})
        services.mark_cheque("receipt", receipt.pk, "cleared", user=self.owner)
        self.assertEqual([c.number for c in services.cheques(status="cleared")], ["123456"])
        self.assertEqual([c.number for c in services.cheques(status="pending")], ["000777"])
        services.mark_cheque("receipt", receipt.pk, "pending", user=self.owner)
        self.assertEqual(len(services.cheques(status="pending")), 2)
        self.assertEqual(ledger.account_balance(self.bank), D("3010.00"))
        self.assertIsNotNone(paid)

    def test_bounce_cancels_the_entry(self):
        customer = party("Meenakshi Water")
        receipt = billing.record_payment(customer, date=TODAY(), mode="cheque", account=self.bank, amount=D("5000"), cheque_no="111",
                                         user=self.owner)
        services.mark_cheque("receipt", receipt.pk, "bounced", user=self.owner, note="Insufficient funds")
        receipt.refresh_from_db()
        self.assertEqual(receipt.status, "cancelled")
        self.assertEqual(ledger.account_balance(self.bank), D("0.00"))
        self.assertEqual([c.status for c in services.cheques()], ["bounced"])
        with self.assertRaises(CashBankError):
            services.mark_cheque("receipt", receipt.pk, "cleared", user=self.owner)

    def test_expense_cheque_bounce(self):
        entry = expenses.record(Category.Kind.EXPENSE, category=Category.objects.get(name="Rent"), date=TODAY(), amount=D("8000"),
                                account=self.bank, mode="cheque", reference="555", user=self.owner)
        services.mark_cheque("expense", entry.pk, "bounced", user=self.owner)
        self.assertEqual(Expense.objects.get(pk=entry.pk).status, "cancelled")
        self.assertEqual(ChequeStatus.objects.get().status, "bounced")

    def test_unknown_cheque_refused(self):
        import uuid
        with self.assertRaises(CashBankError):
            services.mark_cheque("receipt", uuid.uuid4(), "cleared", user=self.owner)
        with self.assertRaises(CashBankError):
            services.mark_cheque("bogus", uuid.uuid4(), "cleared", user=self.owner)


class ScreenTests(Scenario):
    def test_owner_screens(self):
        login_verified(self.client, self.owner)
        services.set_opening(date=TODAY(), amount=D("5000"), account=self.cash, user=self.owner)
        for name, args in [("cash_bank:index", []), ("cash_bank:transfers", []), ("cash_bank:openings", []), ("cash_bank:cheques", []),
                           ("cash_bank:statement", [self.cash.pk])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)
        page = self.client.get(reverse("cash_bank:statement", args=[self.cash.pk]))
        self.assertContains(page, "5000.00")
        xlsx = self.client.get(reverse("cash_bank:statement", args=[self.cash.pk]) + "?export=xlsx")
        self.assertEqual(xlsx.status_code, 200)
        response = self.client.post(reverse("cash_bank:transfers"), {"date": TODAY().isoformat(), "from_account": self.cash.pk,
                                                                     "to_account": self.bank.pk, "amount": "1200"})
        self.assertRedirects(response, reverse("cash_bank:transfers"))
        self.assertEqual(ledger.account_balance(self.bank), D("1200.00"))
        response = self.client.post(reverse("cash_bank:index"), {"kind": "bank", "name": "SBI savings"})
        self.assertRedirects(response, reverse("cash_bank:index"))
        self.assertTrue(Account.objects.filter(name="SBI savings", kind="bank").exists())
        self.client.post(reverse("cash_bank:openings"), {"target": f"account:{self.bank.pk}", "date": TODAY().isoformat(),
                                                         "amount": "700", "side": "debit"})
        self.assertEqual(ledger.account_balance(self.bank), D("1900.00"))

    def test_accounts_role_can_transfer_but_not_post_openings(self):
        user = make_staff(ACCOUNTS, "acc")
        login_verified(self.client, user)
        self.assertEqual(self.client.get(reverse("cash_bank:transfers")).status_code, 200)
        self.assertEqual(self.client.get(reverse("cash_bank:openings")).status_code, 200)
        response = self.client.post(reverse("cash_bank:openings"), {"target": f"account:{self.cash.pk}", "date": TODAY().isoformat(),
                                                                    "amount": "1", "side": "debit"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(OpeningBalance.objects.exists())

    def test_lab_staff_shut_out(self):
        login_verified(self.client, make_staff(LAB_STAFF, "lab"))
        for name in ["cash_bank:index", "cash_bank:transfers", "cash_bank:openings", "cash_bank:cheques"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertEqual(self.client.post(reverse("cash_bank:transfers"), {}).status_code, 403)
