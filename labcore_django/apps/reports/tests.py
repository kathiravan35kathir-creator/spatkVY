"""Reports: GSTR-1 classification, reconciliation with the sales register, GSTR-3B, ageing, ledgers, screens."""
import datetime
import json
from decimal import Decimal as D

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import ACCOUNTS, LAB_STAFF
from apps.billing import services as billing
from apps.billing.models import Document
from apps.billing.testing import KARNATAKA_GSTIN, setup_company
from apps.core import factories
from apps.core.testing import login_verified, make_staff
from apps.ledger import services as ledger
from apps.ledger.models import Account
from apps.parties.models import Party

from . import data

T, S = Document.Type, Document.Status
SAC = "998346"


def line(rate, qty=1, gst=18, sac=SAC):
    return billing.LineData("Analysis", D(qty), D(rate), D(gst), sac_hsn=sac, unit="test")


class ReportScenario(TestCase):
    """One month: B2B (other state), B2CL (other state, unregistered, > 1 lakh), B2CS (home state),
    a B2C small sale to another state, a credit note to a registered buyer, and one cancelled invoice."""

    @classmethod
    def setUpTestData(cls):
        setup_company()
        cls.user = make_staff(ACCOUNTS, "acc")
        cls.today = timezone.localdate()
        cls.start, cls.end = data.month_bounds(cls.today.strftime("%Y-%m"))

        cls.ka, _ = factories.customer("Karnataka Industries", "9876500101")
        cls.ka.gst_registered, cls.ka.gst_number = True, KARNATAKA_GSTIN
        cls.ka.save()
        cls.kerala, _ = factories.customer("Kerala Startup", "9876500102")
        cls.kerala.state_code = "32"
        cls.kerala.save()
        cls.tn, _ = factories.customer("Chennai College", "9876500103")
        cls.tn.state_code = "33"
        cls.tn.save()

        cls.b2b = cls.issue(cls.ka, [line(10000), line(500, qty=2)])          # 11000 + IGST 1980
        cls.b2cl = cls.issue(cls.kerala, [line(100000)])                      # 100000 + IGST 18000 = 118000 > 1 lakh
        cls.b2cs_small_inter = cls.issue(cls.kerala, [line(2000)])            # unregistered other state, small
        cls.b2cs = cls.issue(cls.tn, [line(3000), line(999, gst=0)])          # 3000 + 270 + 270, plus 999 nil rated
        cancelled = cls.issue(cls.tn, [line(700)])
        billing.cancel(cancelled, "Wrong customer", cls.user)
        cls.cn = billing.credit_note_for(cls.b2b, [line(1000)], reason="Retest not needed", user=cls.user)
        cls.cn = billing.issue(cls.cn, cls.user)

    @classmethod
    def issue(cls, party, lines):
        doc = billing.create_draft(T.INVOICE, party, user=cls.user, date=cls.today, lines=lines)
        return billing.issue(doc, cls.user)


class Gstr1Tests(ReportScenario):
    def setUp(self):
        self.r = data.gstr1(self.start, self.end)

    def test_classification(self):
        self.assertEqual({row["number"] for row in self.r.b2b}, {self.b2b.number})
        self.assertEqual({row["gstin"] for row in self.r.b2b}, {KARNATAKA_GSTIN})
        self.assertEqual([row["number"] for row in self.r.b2cl], [self.b2cl.number])
        self.assertEqual(self.r.b2cl[0]["igst"], D("18000.00"))
        self.assertEqual([row["number"] for row in self.r.cdnr], [self.cn.number])
        self.assertEqual(self.r.cdnr[0]["original_number"], self.b2b.number)
        self.assertEqual(self.r.cdnur, [])

    def test_b2cs_grouped_by_state_and_rate(self):
        by_pos = {(row["pos"], row["rate"]): row for row in self.r.b2cs}
        self.assertEqual(set(by_pos), {("32", D("18.00")), ("33", D("18.00"))})
        self.assertEqual((by_pos["32", D("18.00")]["taxable"], by_pos["32", D("18.00")]["igst"]), (D("2000.00"), D("360.00")))
        self.assertEqual(by_pos["32", D("18.00")]["supply"], "INTER")
        tn = by_pos["33", D("18.00")]
        self.assertEqual((tn["taxable"], tn["cgst"], tn["sgst"], tn["igst"]), (D("3000.00"), D("270.00"), D("270.00"), D("0.00")))

    def test_nil_rated_kept_out_of_taxable_tables(self):
        self.assertEqual(self.r.nil, {"intra_unreg": D("999.00")})

    def test_cancelled_invoice_only_in_document_summary(self):
        numbers = {row["number"] for row in self.r.b2b + self.r.b2cl}
        self.assertEqual(len(numbers), 2)
        invoices = self.r.docs[0]
        self.assertEqual((invoices["total"], invoices["cancelled"], invoices["net"]), (5, 1, 4))
        self.assertEqual(self.r.docs[1]["label"], "Credit notes")

    def test_reconciles_with_sales_register(self):
        rows, totals = data.sales_register(self.start, self.end)
        self.assertEqual(self.r.taxable_total(), totals["taxable"])
        # 11000 + 100000 + 2000 + 3999 - 1000
        self.assertEqual(totals["taxable"], D("115999.00"))
        self.assertEqual(len(rows), 5)  # four live invoices and one credit note
        hsn_taxable = sum((row["taxable"] for row in self.r.hsn), D("0"))
        self.assertEqual(hsn_taxable, totals["taxable"])
        hsn_tax = sum((row["igst"] + row["cgst"] + row["sgst"] for row in self.r.hsn), D("0"))
        self.assertEqual(hsn_tax, totals["igst"] + totals["cgst"] + totals["sgst"])

    def test_json_layout(self):
        body = data.gstr1_json(self.r)
        self.assertEqual(body["fp"], self.start.strftime("%m%Y"))
        self.assertEqual(body["b2b"][0]["ctin"], KARNATAKA_GSTIN)
        invoice = body["b2b"][0]["inv"][0]
        self.assertEqual((invoice["inum"], invoice["pos"], invoice["inv_typ"]), (self.b2b.number, "29", "R"))
        self.assertEqual(invoice["itms"][0]["itm_det"]["iamt"], 1980.0)
        self.assertEqual(body["b2cl"][0]["pos"], "32")
        self.assertEqual(body["cdnr"][0]["nt"][0]["ntty"], "C")
        self.assertEqual(body["doc_issue"]["doc_det"][0]["docs"][0]["cancel"], 1)
        json.dumps(body)  # serialisable


class Gstr3bTests(ReportScenario):
    def test_outward_and_unregistered_interstate(self):
        r = data.gstr3b(self.start, self.end)
        _, totals = data.sales_register(self.start, self.end)
        self.assertEqual(r["outward"]["taxable"] + r["nil"], totals["taxable"])
        self.assertEqual(r["nil"], D("999.00"))
        self.assertEqual(r["outward"]["igst"], totals["igst"])
        self.assertEqual(r["unregistered"], [{"pos": "32", "pos_name": "Kerala", "taxable": D("102000.00"), "igst": D("18360.00")}])


class LedgerReportTests(ReportScenario):
    def test_trial_balance_balances(self):
        rows, total_d, total_c = data.trial_balance(self.today)
        self.assertEqual(total_d, total_c)
        income = next(r for r in rows if r["account"].kind == Account.Kind.INCOME)
        self.assertEqual(income["credit"], D("115999.00"))

    def test_party_ledger_matches_balance(self):
        bank = ledger.system_account(Account.Kind.BANK)
        billing.record_payment(self.ka, date=self.today, mode="bank", account=bank, amount=D("5000"), allocations=[(self.b2b, D("5000"))], user=self.user)
        report = data.party_ledger(self.ka, self.start, self.end)
        self.assertEqual(report["closing"], ledger.party_balance(self.ka))
        self.assertEqual(report["opening"], D("0"))
        self.assertEqual(report["closing"], self.b2b.total - self.cn.total - D("5000"))

    def test_day_book_lists_every_voucher(self):
        vouchers = list(data.day_book(self.start, self.end))
        # 5 invoices + 1 reversal + 1 credit note
        self.assertEqual(len(vouchers), 7)


class AgeingTests(ReportScenario):
    def test_buckets_by_days_past_due(self):
        Document.objects.filter(pk=self.b2cl.pk).update(due_date=self.today - datetime.timedelta(days=45))
        Document.objects.filter(pk=self.b2cs.pk).update(due_date=self.today - datetime.timedelta(days=120))
        rows, totals = data.ageing(self.today)
        by_party = {r["party"].pk: r for r in rows}
        self.assertEqual(by_party[self.kerala.pk]["d60"], self.b2cl.total)
        self.assertEqual(by_party[self.kerala.pk]["not_due"], self.b2cs_small_inter.total)
        self.assertEqual(by_party[self.tn.pk]["d90p"], self.b2cs.total)
        self.assertEqual(totals["total"], sum((r["total"] for r in rows), D("0")))

    def test_bucket_edges(self):
        self.assertEqual([data.bucket_of(d) for d in (0, 1, 30, 31, 60, 61, 90, 91)],
                         ["not_due", "d30", "d30", "d60", "d60", "d90", "d90", "d90p"])


class ReportScreenTests(ReportScenario):
    def test_every_report_renders_and_exports(self):
        login_verified(self.client, self.user)
        names = ["index", "sales_register", "gstr1", "gstr3b", "hsn", "outstanding", "party_ledger_pick", "day_book", "trial_balance"]
        for name in names:
            with self.subTest(report=name):
                response = self.client.get(reverse(f"reports:{name}"))
                self.assertEqual(response.status_code, 200)
                if name not in ("index", "party_ledger_pick"):
                    export = self.client.get(reverse(f"reports:{name}"), {"export": "xlsx"})
                    self.assertEqual(export["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        ledger_url = reverse("reports:party_ledger", args=[self.ka.pk])
        self.assertContains(self.client.get(ledger_url), "Opening balance")
        self.assertContains(self.client.get(ledger_url, {"format": "html"}), "Statement of account")
        self.assertEqual(self.client.get(ledger_url, {"export": "xlsx"}).status_code, 200)
        gstr1 = self.client.get(reverse("reports:gstr1"), {"export": "json"})
        self.assertEqual(json.loads(gstr1.content)["b2b"][0]["ctin"], KARNATAKA_GSTIN)
        self.assertContains(self.client.get(reverse("reports:gstr1")), self.b2b.number)

    def test_bad_period_falls_back_to_this_month(self):
        login_verified(self.client, self.user)
        self.assertEqual(self.client.get(reverse("reports:gstr1"), {"period": "garbage"}).status_code, 200)
        self.assertEqual(self.client.get(reverse("reports:sales_register"), {"from": "x", "to": "2026-13-40"}).status_code, 200)

    def test_lab_staff_cannot_open_reports(self):
        login_verified(self.client, make_staff(LAB_STAFF, "tech"))
        for name in ("index", "gstr1", "trial_balance"):
            with self.subTest(report=name):
                self.assertEqual(self.client.get(reverse(f"reports:{name}")).status_code, 403)


class FinancialStatementTests(TestCase):
    """P&L, balance sheet, purchase register and GSTR-3B table 4 from one month of mixed activity."""

    @classmethod
    def setUpTestData(cls):
        from apps.accounts.roles import OWNER
        from apps.billing.testing import gstin
        from apps.cash_bank import services as cash_bank
        from apps.expenses import services as expenses
        from apps.expenses.models import Category
        from apps.purchases import services as purchases
        setup_company()
        expenses.ensure_default_categories()
        cls.user = make_staff(OWNER, "owner")
        cls.today = timezone.localdate()
        cls.cash = Account.objects.get(kind=Account.Kind.CASH, is_system=True)
        cls.bank = Account.objects.get(kind=Account.Kind.BANK, is_system=True)
        cash_bank.set_opening(date=cls.today, amount=D("50000"), account=cls.bank, user=cls.user)
        customer, _ = factories.customer("Chennai College", "9876500103")
        customer.state_code = "33"
        customer.save()
        doc = billing.create_draft(T.INVOICE, customer, user=cls.user, date=cls.today, lines=[line(20000)])
        cls.invoice = billing.issue(doc, cls.user)                                       # income 20000 + 3600 GST
        supplier = Party.objects.create(party_name="Chennai Chemicals", party_type=Party.PartyType.SUPPLIER, phone_number="9876543210",
                                        gst_registered=True, gst_number=gstin("33AAACT9876Q1Z"), state_code="33")
        lines = [purchases.LineData(description="Acetone", qty=D("2"), rate=D("500"), gst_rate=D("18"), sac_hsn="2914")]
        cls.bill = purchases.post(purchases.create_draft(supplier, user=cls.user, lines=lines, supplier_invoice_no="S-1"), cls.user)
        expenses.record(Category.Kind.EXPENSE, category=Category.objects.get(name="Rent"), date=cls.today, amount=D("11800"),
                        account=cls.bank, mode="bank", gst_rate=D("18"), amount_includes_tax=True, supplier_gstin=gstin("33AAACT9876Q1Z"),
                        user=cls.user)                                                 # rent 10000, ITC 900 + 900
        expenses.record(Category.Kind.INCOME, category=Category.objects.get(name="Interest received"), date=cls.today, amount=D("500"),
                        account=cls.bank, mode="bank", user=cls.user)

    def test_profit_and_loss(self):
        r = data.profit_and_loss(self.today.replace(day=1), self.today)
        by = {s["key"]: s["total"] for s in r["sections"]}
        self.assertEqual((by["income"], by["other_income"], by["direct"], by["expenses"]), (D("20000.00"), D("500.00"), D("1000.00"), D("10000.00")))
        self.assertEqual((r["gross_profit"], r["net_profit"]), (D("19000.00"), D("9500.00")))
        self.assertEqual(r["margin"], D("46.3"))

    def test_balance_sheet_balances_and_includes_profit(self):
        r = data.balance_sheet(self.today)
        self.assertTrue(r["balanced"])
        self.assertEqual(r["profit"], D("9500.00"))
        assets = {row["account"].kind: row["amount"] for row in r["assets"]}
        self.assertEqual(assets[Account.Kind.BANK], D("50000.00") - D("11800.00") + D("500.00"))
        self.assertEqual(assets[Account.Kind.DEBTORS], self.invoice.total)
        self.assertEqual(r["total_capital"], D("59500.00"))

    def test_purchase_register_and_gstr3b_itc(self):
        rows, totals = data.purchase_register(self.today.replace(day=1), self.today)
        self.assertEqual([r["bill"] for r in rows], [self.bill])
        self.assertEqual((totals["taxable"], totals["cgst"], totals["total"]), (D("1000.00"), D("90.00"), D("1180.00")))
        i = data.gstr3b_inward(self.today.replace(day=1), self.today)
        self.assertEqual((i["itc_other"]["cgst"], i["itc_other"]["sgst"], i["itc_net"]["igst"]), (D("990.00"), D("990.00"), D("0.00")))
        self.assertEqual(i["rcm"]["taxable"], D("0.00"))

    def test_screens_and_exports(self):
        login_verified(self.client, self.user)
        for name in ["reports:profit_loss", "reports:balance_sheet", "reports:purchase_register", "reports:gstr3b", "reports:index"]:
            page = self.client.get(reverse(name))
            self.assertEqual(page.status_code, 200, name)
            if name != "reports:index":
                self.assertEqual(self.client.get(reverse(name) + "?export=xlsx").status_code, 200, name)
        self.assertContains(self.client.get(reverse("reports:profit_loss")), "9500.00")
        self.assertContains(self.client.get(reverse("reports:gstr3b")), "Net ITC available")
        self.assertContains(self.client.get(reverse("reports:balance_sheet")), "Balanced")

    def test_lab_staff_shut_out(self):
        login_verified(self.client, make_staff(LAB_STAFF, "lab"))
        for name in ["reports:profit_loss", "reports:balance_sheet", "reports:purchase_register"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)
