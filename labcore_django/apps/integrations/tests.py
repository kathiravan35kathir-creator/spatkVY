"""Payment links (test provider + signed webhooks), e-invoice payload/IRN, e-way bill, screens and permissions.
No test here touches the network: real providers are only exercised through signature checks and parsing."""
import base64
import datetime
import hashlib
import hmac
import json
from decimal import Decimal as D

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import LAB_STAFF, OWNER
from apps.billing import services as billing
from apps.billing.models import Document
from apps.billing.testing import KARNATAKA_GSTIN, setup_company
from apps.core import factories
from apps.core.testing import login_verified, make_staff

from . import providers, services
from .models import EInvoice, EWayBill, PaymentLink
from .services import IntegrationError

SAC = "998346"


class Scenario(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_company()
        cls.owner = make_staff(OWNER, "owner")
        cls.customer, _ = factories.customer("Karnataka Industries", "9876500101")
        cls.customer.gst_registered, cls.customer.gst_number = True, KARNATAKA_GSTIN
        cls.customer.save()
        doc = billing.create_draft(Document.Type.INVOICE, cls.customer, user=cls.owner,
                                   lines=[billing.LineData("Tensile test", D("2"), D("5000"), D("18"), sac_hsn=SAC, unit="test")])
        cls.invoice = billing.issue(doc, cls.owner)


class PaymentLinkTests(Scenario):
    def test_test_link_paid_records_receipt_once(self):
        link = services.create_payment_link(self.invoice, user=self.owner)
        self.assertTrue(link.test and link.provider_ref.startswith("TEST-PL-"))
        self.assertEqual(link.amount, D("11800.00"))
        self.assertEqual(services.create_payment_link(self.invoice, user=self.owner), link)  # open link reused
        services.mark_link_paid(link, gateway_payment_id="TEST-PAY-1", user=self.owner)
        services.mark_link_paid(link, gateway_payment_id="TEST-PAY-1", user=self.owner)   # webhook retry: no second receipt
        self.invoice.refresh_from_db()
        self.assertEqual((self.invoice.status, self.invoice.balance_due), (Document.Status.PAID, D("0.00")))
        self.assertEqual(self.invoice.allocations.count(), 1)
        with self.assertRaises(IntegrationError):
            services.create_payment_link(self.invoice, user=self.owner)

    @override_settings(PAYMENT_PROVIDER="razorpay", RAZORPAY_WEBHOOK_SECRET="whsec-test")
    def test_razorpay_webhook_signature(self):
        link = PaymentLink.objects.create(document=self.invoice, amount=D("11800.00"), provider="razorpay", provider_ref="plink_ABC",
                                          url="https://rzp.io/i/x")
        body = json.dumps({"event": "payment_link.paid", "payload": {"payment_link": {"entity": {"id": "plink_ABC", "amount_paid": 1180000}},
                                                                      "payment": {"entity": {"id": "pay_123"}}}}).encode()
        url = reverse("integrations:webhook", args=["razorpay"])
        bad = self.client.post(url, body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE="00")
        self.assertEqual(bad.status_code, 400)
        sig = hmac.new(b"whsec-test", body, hashlib.sha256).hexdigest()
        ok = self.client.post(url, body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=sig)   # no login needed
        self.assertEqual(ok.status_code, 200)
        link.refresh_from_db()
        self.assertEqual((link.status, link.gateway_payment_id), ("paid", "pay_123"))

    @override_settings(CASHFREE_SECRET_KEY="cf-secret")
    def test_cashfree_signature_and_parse(self):
        body = json.dumps({"data": {"link": {"link_id": "L1", "link_status": "PAID", "link_amount_paid": 10}, "order": {"transaction_id": 9}}}).encode()
        stamp = "1700000000"
        sig = base64.b64encode(hmac.new(b"cf-secret", stamp.encode() + body, hashlib.sha256).digest()).decode()
        cf = providers.Cashfree()
        self.assertTrue(cf.verify_webhook(body, {"x-webhook-signature": sig, "x-webhook-timestamp": stamp}))
        self.assertFalse(cf.verify_webhook(body, {"x-webhook-signature": sig, "x-webhook-timestamp": "1"}))
        self.assertEqual(cf.parse_webhook(body).ref, "L1")

    def test_unknown_webhook_provider_and_real_provider_without_keys(self):
        self.assertEqual(self.client.post(reverse("integrations:webhook", args=["paypal"]), b"{}", content_type="application/json").status_code, 404)
        with self.assertRaises(providers.ProviderError):
            providers.Razorpay().create_link(self.invoice, D("1"))


class EInvoiceTests(Scenario):
    def test_payload_and_test_irn(self):
        payload = services.einvoice_payload(self.invoice)
        self.assertEqual(payload["DocDtls"]["No"], self.invoice.number)
        self.assertEqual(payload["BuyerDtls"]["Gstin"], KARNATAKA_GSTIN)
        self.assertEqual(payload["ValDtls"]["TotInvVal"], 11800.0)
        self.assertEqual(payload["ItemList"][0]["IsServc"], "Y")
        self.assertEqual(payload["ValDtls"]["IgstVal"], 1800.0)
        row = services.generate_einvoice(self.invoice, user=self.owner)
        self.assertTrue(row.test and row.irn.startswith("TEST-"))
        with self.assertRaises(IntegrationError):
            services.generate_einvoice(self.invoice, user=self.owner)
        services.cancel_einvoice(row, "Data entry mistake", user=self.owner)
        row.refresh_from_db()
        self.assertEqual(row.status, "cancelled")

    def test_irn_cancel_after_24_hours_refused_and_b2c_refused(self):
        row = services.generate_einvoice(self.invoice, user=self.owner)
        EInvoice.objects.filter(pk=row.pk).update(ack_date=timezone.now() - datetime.timedelta(hours=25))
        row.refresh_from_db()
        with self.assertRaises(IntegrationError):
            services.cancel_einvoice(row, "late", user=self.owner)
        b2c, _ = factories.customer("Walk in", "9876500199")
        doc = billing.issue(billing.create_draft(Document.Type.INVOICE, b2c, user=self.owner,
                                                 lines=[billing.LineData("Test", D("1"), D("100"), D("18"), sac_hsn=SAC)]), self.owner)
        with self.assertRaises(IntegrationError):
            services.generate_einvoice(doc, user=self.owner)

    def test_eway_bill(self):
        with self.assertRaises(IntegrationError):
            services.generate_eway(self.invoice, user=self.owner, distance_km=120)
        row = services.generate_eway(self.invoice, user=self.owner, distance_km=450, vehicle_no="tn 38 ab 1234")
        self.assertTrue(row.number.startswith("TEST-"))
        self.assertEqual(row.vehicle_no, "TN 38 AB 1234")
        days = (timezone.localtime(row.valid_until).date() - timezone.localtime(row.generated_at).date()).days
        self.assertEqual(days, 3)  # 450 km -> 3 days
        with self.assertRaises(IntegrationError):
            services.generate_eway(self.invoice, user=self.owner, distance_km=10, vehicle_no="TN01")
        services.cancel_eway(row, "Vehicle changed", user=self.owner)
        self.assertEqual(EWayBill.objects.get().status, "cancelled")


class ScreenTests(Scenario):
    def test_owner_flow_through_pages(self):
        login_verified(self.client, self.owner)
        self.assertEqual(self.client.get(reverse("integrations:index")).status_code, 200)
        self.client.post(reverse("integrations:link_create", args=[self.invoice.pk]))
        link = PaymentLink.objects.get()
        page = self.client.get(reverse("billing:doc", args=[self.invoice.pk]))
        self.assertContains(page, link.url)
        self.assertContains(page, "Generate IRN")
        self.assertEqual(self.client.get(reverse("integrations:test_pay", args=[link.provider_ref])).status_code, 200)
        self.client.post(reverse("integrations:test_pay", args=[link.provider_ref]))
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, Document.Status.PAID)
        self.client.post(reverse("integrations:einvoice_create", args=[self.invoice.pk]))
        self.client.post(reverse("integrations:eway_create", args=[self.invoice.pk]), {"mode": "1", "vehicle_no": "TN01AB1", "distance_km": "50"})
        self.assertTrue(EInvoice.objects.exists() and EWayBill.objects.exists())

    def test_lab_staff_cannot_create(self):
        login_verified(self.client, make_staff(LAB_STAFF, "lab"))
        self.assertEqual(self.client.post(reverse("integrations:link_create", args=[self.invoice.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("integrations:einvoice_create", args=[self.invoice.pk])).status_code, 403)
        self.assertFalse(PaymentLink.objects.exists())
