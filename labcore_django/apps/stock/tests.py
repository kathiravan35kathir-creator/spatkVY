"""Stock: purchase in, sale out, returns, cancellation reversals, batches (FEFO), serials, adjustments, transfers,
opening stock, barcode, POS and permissions. Lab tests and services never move stock."""
import datetime
import json
from decimal import Decimal as D

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import ACCOUNTS, LAB_STAFF, OWNER
from apps.billing import services as billing
from apps.billing.models import Document
from apps.billing.testing import gstin, setup_company
from apps.core import factories
from apps.core.testing import login_verified, make_staff
from apps.items.models import Item
from apps.ledger.models import Account
from apps.parties.models import Party
from apps.purchases import services as purchases

from . import barcode, services
from .models import Batch, Godown, Movement, SerialNumber
from .services import StockError

TODAY = timezone.localdate


def item(sku, name, **kw):
    kw.setdefault("purchase_price", D("100"))
    kw.setdefault("sale_price", D("150"))
    return Item.objects.create(sku=sku, name=name, item_type=Item.ItemType.PRODUCT, unit="l", tax_rate=D("18"), **kw)


class Scenario(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_company()
        cls.owner = make_staff(OWNER, "owner")
        cls.acetone = item("ACE-1L", "Acetone 1 L", reorder_level=D("5"))
        cls.buffer = item("BUF-7", "Buffer pH 7", track_batches=True)
        cls.service = Item.objects.create(sku="CAL-SVC", name="Calibration visit", item_type=Item.ItemType.SERVICE, sale_price=D("2000"),
                                          tax_rate=D("18"), track_inventory=False)
        cls.supplier = Party.objects.create(party_name="Chennai Chemicals", party_type=Party.PartyType.SUPPLIER, phone_number="9876543210",
                                            gst_registered=True, gst_number=gstin("33AAACT9876Q1Z"), state_code="33")
        cls.customer, _ = factories.customer("Chennai College", "9876500103")
        cls.customer.state_code = "33"
        cls.customer.save()
        cls.main = services.default_godown()

    def buy(self, it, qty, rate="100", number="S-1"):
        lines = [purchases.LineData(description=it.name, qty=D(qty), rate=D(rate), gst_rate=D("18"), item=it, sac_hsn="2914")]
        return purchases.post(purchases.create_draft(self.supplier, user=self.owner, lines=lines, supplier_invoice_no=number), self.owner)

    def sell(self, *pairs, doc_type=Document.Type.INVOICE):
        lines = [billing.LineData(it.name, D(qty), it.sale_price, D("18"), item=it) for it, qty in pairs]
        return billing.issue(billing.create_draft(doc_type, self.customer, user=self.owner, lines=lines), self.owner)


class MovementTests(Scenario):
    def test_purchase_adds_and_invoice_removes_stock(self):
        self.buy(self.acetone, "10", rate="120")
        self.assertEqual(services.on_hand(self.acetone), D("10"))
        self.assertEqual(services.average_cost(self.acetone), D("120.00"))
        invoice = self.sell((self.acetone, "3"), (self.service, "1"))
        self.assertEqual(services.on_hand(self.acetone), D("7"))
        self.assertFalse(Movement.objects.filter(item=self.service).exists())
        billing.cancel(invoice, "Wrong customer", self.owner)
        self.assertEqual(services.on_hand(self.acetone), D("10"))
        self.assertEqual(Movement.objects.filter(kind=Movement.Kind.REVERSAL).count(), 1)

    def test_cancel_bill_and_purchase_return(self):
        bill = self.buy(self.acetone, "10")
        ret = purchases.post(purchases.return_for(bill, user=self.owner), self.owner)
        self.assertEqual(services.on_hand(self.acetone), D("0"))
        purchases.cancel(ret, "Not returned", self.owner)
        self.assertEqual(services.on_hand(self.acetone), D("10"))
        purchases.cancel(bill, "Duplicate", self.owner)
        self.assertEqual(services.on_hand(self.acetone), D("0"))

    def test_credit_note_returns_stock_and_negative_is_allowed(self):
        invoice = self.sell((self.acetone, "2"))
        self.assertEqual(services.on_hand(self.acetone), D("-2"))  # warns on screen, never blocks billing
        note = billing.credit_note_for(invoice, [billing.LineData("Acetone 1 L", D("1"), D("150"), D("18"), item=self.acetone)],
                                       reason="Returned", user=self.owner)
        billing.issue(note, self.owner)
        self.assertEqual(services.on_hand(self.acetone), D("-1"))
        draft = billing.create_draft(Document.Type.INVOICE, self.customer, user=self.owner,
                                     lines=[billing.LineData("Acetone 1 L", D("4"), D("150"), D("18"), item=self.acetone)])
        self.assertEqual([(i, need) for i, need, _ in services.shortfalls(draft)], [(self.acetone, D("4"))])

    def test_quotation_moves_nothing(self):
        self.sell((self.acetone, "5"), doc_type=Document.Type.QUOTATION)
        self.assertFalse(Movement.objects.exists())

    def test_movements_are_append_only(self):
        self.buy(self.acetone, "1")
        m = Movement.objects.get()
        with self.assertRaises(ValueError):
            m.save()
        with self.assertRaises(ValueError):
            m.delete()


class BatchSerialTests(Scenario):
    def test_batches_fefo(self):
        self.buy(self.buffer, "5", number="S-1")
        self.buy(self.buffer, "5", number="S-2")
        first, second = Batch.objects.order_by("created_at")
        second.expiry_date = TODAY() + datetime.timedelta(days=10)
        first.expiry_date = TODAY() + datetime.timedelta(days=100)
        second.save()
        first.save()
        self.sell((self.buffer, "7"))
        self.assertEqual(services.on_hand(self.buffer, batch=second), D("0"))   # earliest expiry used first
        self.assertEqual(services.on_hand(self.buffer, batch=first), D("3"))
        self.assertEqual([r["batch"] for r in services.batches(expiring_within=30)], [])  # second is empty now
        self.assertEqual([r["batch"] for r in services.batches(expiring_within=120)], [first])

    def test_serials(self):
        self.acetone.track_serials = True
        self.acetone.save()
        added, skipped = services.add_serials(self.acetone, ["SN1", "SN2", "SN1", ""], user=self.owner)
        self.assertEqual((len(added), skipped), (2, ["SN1"]))
        invoice = self.sell((self.acetone, "1"))
        services.set_serial_status(added[0], "sold", user=self.owner, document=invoice)
        with self.assertRaises(StockError):
            services.set_serial_status(added[1], "sold", user=self.owner)
        billing.cancel(invoice, "Returned", self.owner)
        self.assertEqual(SerialNumber.objects.get(serial="SN1").status, "in_stock")


class ManualTests(Scenario):
    def test_adjust_transfer_and_opening(self):
        store = Godown.objects.create(name="Store room")
        services.adjust(self.acetone, D("8"), reason="Count", user=self.owner)
        services.transfer(self.acetone, D("3"), from_godown=self.main, to_godown=store, user=self.owner)
        self.assertEqual((services.on_hand(self.acetone, godown=self.main), services.on_hand(self.acetone, godown=store)), (D("5"), D("3")))
        with self.assertRaises(StockError):
            services.transfer(self.acetone, D("30"), from_godown=self.main, to_godown=store, user=self.owner)
        with self.assertRaises(StockError):
            services.adjust(self.service, D("1"), reason="x", user=self.owner)
        self.acetone.opening_stock = D("20")
        self.acetone.save()
        services.post_opening(self.acetone, user=self.owner)
        services.post_opening(self.acetone, user=self.owner)  # replaces, does not double
        self.assertEqual(services.on_hand(self.acetone), D("28"))
        rows = {r["item"]: r for r in services.summary()}
        self.assertFalse(rows[self.acetone]["low"])
        self.assertNotIn(self.service, rows)

    def test_barcode(self):
        self.assertEqual(len(barcode.PATTERNS), 106)
        self.assertTrue(all(sum(map(int, p)) == 11 for p in barcode.PATTERNS))
        self.assertEqual(barcode.encode("A")[-1], (104 + 33) % 103)
        self.assertIn("<svg", barcode.svg("ACE-1L"))
        with self.assertRaises(ValueError):
            barcode.encode("ஆ")
        self.assertEqual(services.find_item("ace-1l"), self.acetone)


class ScreenTests(Scenario):
    def test_owner_screens(self):
        login_verified(self.client, self.owner)
        self.buy(self.buffer, "4")
        batch = Batch.objects.get()
        for name, args in [("stock:index", []), ("stock:adjust", []), ("stock:transfer", []), ("stock:godowns", []), ("stock:batches", []),
                           ("stock:serials", []), ("stock:openings", []), ("stock:labels", []), ("stock:pos", []), ("stock:item", [self.buffer.pk]),
                           ("stock:batch", [batch.pk])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)
        self.assertContains(self.client.get(reverse("stock:labels") + f"?item={self.acetone.pk}&copies=2"), 'aria-label="Barcode ACE-1L"', count=2)
        self.assertEqual(self.client.get(reverse("stock:index") + "?export=xlsx").status_code, 200)
        found = self.client.get(reverse("stock:lookup") + "?code=ACE-1L").json()["items"]
        self.assertEqual(found[0]["name"], "Acetone 1 L")
        response = self.client.post(reverse("stock:adjust"), {"item": self.acetone.pk, "direction": "add", "qty": "6", "date": TODAY().isoformat(),
                                                              "reason": "Found in store"})
        self.assertRedirects(response, reverse("stock:item", args=[self.acetone.pk]))
        self.assertEqual(services.on_hand(self.acetone), D("6"))

    def test_pos_sale_issues_invoice_records_payment_and_moves_stock(self):
        login_verified(self.client, self.owner)
        cash = Account.objects.get(kind=Account.Kind.CASH, is_system=True)
        cart = [{"id": str(self.acetone.pk), "qty": 2, "rate": "150", "disc": 0}]
        response = self.client.post(reverse("stock:pos"), {"customer": self.customer.pk, "account": cash.pk, "mode": "cash", "paid": "1",
                                                           "cart": json.dumps(cart)})
        doc = Document.objects.get(doc_type=Document.Type.INVOICE)
        self.assertRedirects(response, reverse("stock:pos") + f"?printed={doc.pk}")
        self.assertEqual((doc.total, doc.status), (D("354.00"), Document.Status.PAID))
        self.assertEqual(services.on_hand(self.acetone), D("-2"))
        page = self.client.get(reverse("stock:thermal", args=[doc.pk]) + "?w=58")
        self.assertContains(page, "354.00")
        self.assertContains(page, "58mm")

    def test_pos_rejects_bad_cart(self):
        login_verified(self.client, self.owner)
        cash = Account.objects.get(kind=Account.Kind.CASH, is_system=True)
        self.client.post(reverse("stock:pos"), {"customer": self.customer.pk, "account": cash.pk, "mode": "cash", "cart": "not json"})
        self.client.post(reverse("stock:pos"), {"customer": self.customer.pk, "account": cash.pk, "mode": "cash", "cart": "[]"})
        self.assertFalse(Document.objects.exists())

    def test_permissions(self):
        login_verified(self.client, make_staff(LAB_STAFF, "lab"))
        self.assertEqual(self.client.get(reverse("stock:index")).status_code, 200)
        self.assertEqual(self.client.post(reverse("stock:adjust"), {}).status_code, 403)
        self.assertEqual(self.client.get(reverse("stock:pos")).status_code, 403)
        self.client.logout()
        login_verified(self.client, make_staff(ACCOUNTS, "acc"))
        self.assertEqual(self.client.get(reverse("stock:pos")).status_code, 200)
