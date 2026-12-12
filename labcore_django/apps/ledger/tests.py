import datetime
from decimal import Decimal as D

from django.db import DatabaseError, connection, transaction
from django.test import TestCase

from . import services as ledger
from .models import Account, Entry, FinancialYear, Voucher


def acc(kind):
    return ledger.system_account(kind)


class FinancialYearTests(TestCase):
    def test_april_to_march(self):
        self.assertEqual(FinancialYear.for_date(datetime.date(2026, 12, 8)).code, "26-27")
        self.assertEqual(FinancialYear.for_date(datetime.date(2027, 3, 31)).code, "26-27")
        self.assertEqual(FinancialYear.for_date(datetime.date(2027, 4, 1)).code, "27-28")
        fy = FinancialYear.for_date(datetime.date(2026, 4, 1))
        self.assertEqual((fy.start_date, fy.end_date), (datetime.date(2026, 4, 1), datetime.date(2027, 3, 31)))


class PostingTests(TestCase):
    day = datetime.date(2026, 12, 8)

    def test_chart_of_accounts_is_seeded(self):
        kinds = set(Account.objects.filter(is_system=True).values_list("kind", flat=True))
        for kind in ["cash", "bank", "debtors", "tds_receivable", "advances", "output_cgst", "output_sgst", "output_igst", "income", "round_off"]:
            self.assertIn(kind, kinds)

    def test_balanced_voucher_posts(self):
        v = ledger.post(Voucher.Type.JOURNAL, self.day, [ledger.Line(acc("cash"), debit=D("100")), ledger.Line(acc("income"), credit=D("100"))])
        self.assertEqual(v.entries.count(), 2)
        self.assertEqual(ledger.account_balance(acc("cash")), D("100.00"))
        self.assertFalse(ledger.unbalanced_vouchers().exists())

    def test_unbalanced_voucher_is_refused(self):
        with self.assertRaises(ledger.LedgerError):
            ledger.post(Voucher.Type.JOURNAL, self.day, [ledger.Line(acc("cash"), debit=D("100")), ledger.Line(acc("income"), credit=D("99"))])
        self.assertFalse(Voucher.objects.exists())

    def test_negative_amount_moves_to_other_side_and_zero_lines_dropped(self):
        v = ledger.post(Voucher.Type.JOURNAL, self.day, [ledger.Line(acc("cash"), debit=D("10")), ledger.Line(acc("round_off"), credit=D("-0.50")),
                                                         ledger.Line(acc("income"), credit=D("10.50")), ledger.Line(acc("output_igst"), credit=D("0"))])
        self.assertEqual(v.entries.count(), 3)
        self.assertEqual(v.entries.get(account__kind="round_off").debit, D("0.50"))

    def test_database_refuses_unbalanced_voucher_at_commit(self):
        """Second layer: even bypassing post(), PostgreSQL rejects an unbalanced voucher."""
        fy = FinancialYear.for_date(self.day)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                v = Voucher.objects.create(fy=fy, voucher_type=Voucher.Type.JOURNAL, date=self.day)
                Entry.objects.create(voucher=v, account=acc("cash"), debit=D("5"))
                with connection.cursor() as cursor:
                    cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    def test_entries_are_append_only_in_the_database(self):
        ledger.post(Voucher.Type.JOURNAL, self.day, [ledger.Line(acc("cash"), debit=D("1")), ledger.Line(acc("income"), credit=D("1"))])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                Entry.objects.all().update(debit=D("2"))
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                Voucher.objects.all().delete()
        with self.assertRaises(RuntimeError):
            Entry.objects.first().delete()

    def test_reverse_mirrors_and_cannot_repeat(self):
        v = ledger.post(Voucher.Type.JOURNAL, self.day, [ledger.Line(acc("cash"), debit=D("40")), ledger.Line(acc("income"), credit=D("40"))])
        mirror = ledger.reverse(v, self.day)
        self.assertEqual(mirror.reverses, v)
        self.assertEqual(ledger.account_balance(acc("cash")), D("0.00"))
        with self.assertRaises(ledger.LedgerError):
            ledger.reverse(v, self.day)

    def test_locked_period_refuses_posting(self):
        fy = FinancialYear.for_date(self.day)
        fy.locked_until = self.day
        fy.save()
        with self.assertRaises(ledger.PeriodLocked):
            ledger.post(Voucher.Type.JOURNAL, self.day, [ledger.Line(acc("cash"), debit=D("1")), ledger.Line(acc("income"), credit=D("1"))])
        ledger.post(Voucher.Type.JOURNAL, self.day + datetime.timedelta(days=1),
                    [ledger.Line(acc("cash"), debit=D("1")), ledger.Line(acc("income"), credit=D("1"))])
