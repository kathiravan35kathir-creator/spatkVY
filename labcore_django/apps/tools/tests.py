"""Recurring invoices, overdue reminders, Excel import (preview, duplicates, confirm) and Tally XML export."""
import datetime
import xml.etree.ElementTree as ET
from decimal import Decimal as D
from io import BytesIO, StringIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook

from apps.accounts.roles import LAB_STAFF, OWNER
from apps.billing import services as billing
from apps.billing.models import Document
from apps.billing.testing import setup_company
from apps.core import factories
from apps.core.testing import login_verified, make_staff
from apps.items.models import Item
from apps.ledger.models import Voucher
from apps.notify.models import MessageLog
from apps.parties.models import Party

from . import dataio, services
from .models import RecurringInvoice

SAC = "998346"


def xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer


class Scenario(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_company()
        cls.owner = make_staff(OWNER, "owner")
        cls.customer, _ = factories.customer("Chennai College", "9876500103")
        cls.customer.email = "accounts@college.example"
        cls.customer.save()

    def invoice(self, date=None, due=None):
        doc = billing.create_draft(Document.Type.INVOICE, self.customer, user=self.owner, date=date or timezone.localdate(),
                                   lines=[billing.LineData("Water analysis", D("1"), D("1000"), D("18"), sac_hsn=SAC)])
        doc = billing.issue(doc, self.owner)
        if due:
            Document.objects.filter(pk=doc.pk).update(due_date=due)
            doc.refresh_from_db()
        return doc


class RecurringTests(Scenario):
    def test_add_months_keeps_month_end(self):
        self.assertEqual(services.add_months(datetime.date(2027, 1, 31), 1), datetime.date(2027, 2, 28))
        self.assertEqual(services.add_months(datetime.date(2026, 11, 15), 3), datetime.date(2027, 2, 15))

    def test_make_due_creates_catches_up_and_is_idempotent(self):
        source = self.invoice()
        today = timezone.localdate()
        start = services.add_months(today, -2)
        schedule = services.schedule_from(source, name="Monthly AMC", every_months=1, start=start, auto_issue=True, user=self.owner)
        made = services.make_due(today, user=self.owner)
        self.assertEqual(len(made), 3)  # two missed months and this month
        self.assertTrue(all(d.status == Document.Status.ISSUED and d.total == source.total for _, d in made))
        self.assertEqual(services.make_due(today, user=self.owner), [])
        schedule.refresh_from_db()
        self.assertEqual((schedule.runs, schedule.next_date), (3, services.add_months(start, 3)))

    def test_draft_mode_end_date_and_command(self):
        source = self.invoice()
        today = timezone.localdate()
        services.schedule_from(source, name="Quarterly", every_months=3, start=today, end_date=today, user=self.owner)
        call_command("make_recurring", stdout=StringIO())
        doc = Document.objects.filter(status=Document.Status.DRAFT).get()
        self.assertEqual(doc.total, source.total)
        self.assertTrue(RecurringInvoice.objects.get().is_paused)
        with self.assertRaises(ValueError):
            services.schedule_from(source, name="x", every_months=13, start=today)


class ReminderTests(Scenario):
    def test_reminders_once_a_week(self):
        today = timezone.localdate()
        late = self.invoice(due=today - datetime.timedelta(days=10))
        self.invoice(due=today + datetime.timedelta(days=5))  # not yet due
        sent, skipped = services.send_reminders(today)
        self.assertEqual([d for d, _ in sent], [late])
        self.assertTrue(MessageLog.objects.filter(template_key="payment_reminder", related_id=str(late.pk)).exists())
        sent, skipped = services.send_reminders(today)
        self.assertEqual((sent, [why for _, why in skipped]), ([], ["reminded recently"]))


class ImportTests(Scenario):
    def test_party_import_preview_and_confirm(self):
        f = xlsx([dataio.KINDS["parties"]["columns"],
                  ["New Lab", "customer", "9123456780", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", ""],
                  ["Dup", "customer", "9876500103", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", ""],
                  ["Bad phone", "customer", "12", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", ""]])
        rows = dataio.read("parties", f)
        self.assertEqual([r["status"] for r in rows], ["new", "duplicate", "error"])
        made, skipped = dataio.create("parties", [r for r in rows if r["status"] == "new"], user=self.owner)
        self.assertEqual((len(made), skipped), (1, 0))
        self.assertTrue(Party.objects.filter(party_name="New Lab").exists())
        made, skipped = dataio.create("parties", [r for r in rows if r["status"] == "new"], user=self.owner)
        self.assertEqual((len(made), skipped), (0, 1))  # never imported twice

    def test_item_import_through_screens(self):
        login_verified(self.client, self.owner)
        template = self.client.get(reverse("tools:import_template", args=["items"]))
        self.assertEqual(template.status_code, 200)
        f = xlsx([["SKU", "Name", "Item type", "Unit", "Tax rate", "Sale price", "Track inventory"],
                  ["ace-1l", "Acetone 1 L", "Product", "l", "18", "650", "yes"],
                  ["ace-1l", "Acetone again", "product", "l", "18", "650", ""]])
        upload = SimpleUploadedFile("items.xlsx", f.read(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        page = self.client.post(reverse("tools:import", args=["items"]), {"file": upload})
        self.assertContains(page, "1 new")
        self.assertFalse(Item.objects.filter(sku="ACE-1L").exists())  # nothing saved before confirming
        self.client.post(reverse("tools:import_confirm", args=["items"]))
        item = Item.objects.get(sku="ACE-1L")
        self.assertEqual((item.item_type, item.sale_price, item.track_inventory), ("product", D("650.00"), True))

    def test_bad_file_and_missing_columns(self):
        with self.assertRaises(ValueError):
            dataio.read("items", BytesIO(b"not excel"))
        with self.assertRaises(ValueError):
            dataio.read("items", xlsx([["Name"], ["x"]]))


class TallyAndScreenTests(Scenario):
    def test_tally_xml_balances(self):
        self.invoice()
        vouchers = Voucher.objects.prefetch_related("entries__account", "entries__party")
        root = ET.fromstring(dataio.tally_xml(vouchers, "SparkVy"))
        vouchers = root.findall(".//VOUCHER")
        self.assertEqual(vouchers[0].get("VCHTYPE"), "Sales")
        amounts = [D(a.text) for a in vouchers[0].findall(".//AMOUNT")]
        self.assertEqual(sum(amounts), D("0"))
        self.assertIn("Chennai College", [l.get("NAME") for l in root.findall(".//LEDGER")])

    def test_screens_and_permissions(self):
        doc = self.invoice(due=timezone.localdate() - datetime.timedelta(days=3))
        login_verified(self.client, self.owner)
        self.assertContains(self.client.get(reverse("tools:index")), doc.number)
        self.assertEqual(self.client.get(reverse("tools:recurring_new", args=[doc.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("tools:tally")).status_code, 200)
        self.assertContains(self.client.get(reverse("billing:doc", args=[doc.pk])), "Repeat this invoice")
        self.client.post(reverse("tools:reminders_run"), {"doc": doc.pk})
        self.assertTrue(MessageLog.objects.filter(template_key="payment_reminder").exists())
        self.client.logout()
        login_verified(self.client, make_staff(LAB_STAFF, "lab"))
        self.assertEqual(self.client.post(reverse("tools:reminders_run")).status_code, 403)
        self.assertEqual(self.client.get(reverse("tools:import", args=["parties"])).status_code, 403)
        self.assertEqual(self.client.get(reverse("tools:tally")).status_code, 403)
