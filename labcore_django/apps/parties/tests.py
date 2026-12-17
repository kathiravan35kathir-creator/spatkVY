from apps.core.testing import login_verified
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.core.management import call_command
from io import StringIO
from .forms import PartyForm
from .models import Party

def party_data(**overrides):
    data={"party_name":"Aqua Labs","party_type":"customer","phone_number":"9876543210","alternate_phone":"","email":"accounts@aqualabs.in","contact_person":"Anand","company_name":"Aqua Labs Pvt Ltd","display_name":"Aqua Labs","party_code":"","gst_registered":False,"gst_number":"","pan_number":"","business_type":"private_limited","opening_balance":"1000","balance_type":"receive","credit_limit":"50000","billing_address_line_1":"12 Research Road","billing_address_line_2":"","billing_city":"Chennai","billing_state":"Tamil Nadu","billing_pincode":"600001","billing_country":"India","shipping_same_as_billing":True,"shipping_address_line_1":"","shipping_address_line_2":"","shipping_city":"","shipping_state":"","shipping_pincode":"","shipping_country":"","notes":"","is_active":True}
    data.update(overrides); return data

class PartyTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_superuser("owner","owner@example.com","StrongPass123!"); login_verified(self.client, self.user)
        self.party=Party.objects.create(party_name="Aqua Labs",party_type="customer",phone_number="9876543210",company_name="Aqua Labs Pvt Ltd",opening_balance=1000,balance_type="receive",created_by=self.user,updated_by=self.user)
    def test_party_creation_and_automatic_code(self):
        response=self.client.post(reverse("parties:add"),party_data(party_name="New Customer",phone_number="9876500001")); self.assertEqual(response.status_code,302)
        created=Party.objects.get(party_name="New Customer"); self.assertRegex(created.party_code,r"^CUS-\d{4,}$")
    def test_form_detail_and_edit_pages(self):
        self.assertEqual(self.client.get(reverse("parties:add")).status_code,200)
        self.assertContains(self.client.get(self.party.get_absolute_url()),"Party Transactions")
        response=self.client.post(reverse("parties:edit",args=[self.party.pk]),party_data(party_name="Aqua Labs Updated",party_code=self.party.party_code))
        self.assertEqual(response.status_code,302); self.party.refresh_from_db(); self.assertEqual(self.party.party_name,"Aqua Labs Updated")
    def test_type_specific_code_generation(self):
        supplier=Party.objects.create(party_name="Supplier",party_type="supplier",phone_number="9876500002")
        both=Party.objects.create(party_name="Both",party_type="both",phone_number="9876500003")
        self.assertTrue(supplier.party_code.startswith("SUP-")); self.assertTrue(both.party_code.startswith("CSP-"))
    def test_duplicate_code_is_prevented(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic(): Party.objects.create(party_name="Duplicate",phone_number="9876500004",party_code=self.party.party_code)
    def test_gst_required_and_format_validation(self):
        missing=PartyForm(data=party_data(gst_registered=True,gst_number="")); self.assertFalse(missing.is_valid()); self.assertIn("gst_number",missing.errors)
        invalid=PartyForm(data=party_data(gst_registered=True,gst_number="INVALID")); self.assertFalse(invalid.is_valid()); self.assertIn("gst_number",invalid.errors)
    def test_phone_and_alternate_phone_validation(self):
        invalid=PartyForm(data=party_data(phone_number="12345")); self.assertFalse(invalid.is_valid()); self.assertIn("phone_number",invalid.errors)
        same=PartyForm(data=party_data(alternate_phone="9876543210")); self.assertFalse(same.is_valid()); self.assertIn("alternate_phone",same.errors)
    def test_search(self):
        response=self.client.get(reverse("parties:index"),{"q":"Aqua"}); self.assertContains(response,"Aqua Labs")
        response=self.client.get(reverse("parties:index"),{"q":"not-found"}); self.assertNotContains(response,"Aqua Labs Pvt Ltd")
    def test_filters(self):
        Party.objects.create(party_name="Vendor",party_type="supplier",phone_number="9876500005",balance_type="pay",is_active=False)
        response=self.client.get(reverse("parties:index"),{"type":"supplier","balance":"pay","status":"inactive"}); self.assertContains(response,"Vendor"); self.assertNotContains(response,"Aqua Labs Pvt Ltd")
    def test_deactivate_and_reactivate_without_delete(self):
        self.client.post(reverse("parties:deactivate",args=[self.party.pk])); self.party.refresh_from_db(); self.assertFalse(self.party.is_active); self.assertFalse(self.party.is_deleted)
        self.client.post(reverse("parties:reactivate",args=[self.party.pk])); self.party.refresh_from_db(); self.assertTrue(self.party.is_active); self.assertTrue(Party.objects.filter(pk=self.party.pk).exists())
    def test_pagination_preserves_query(self):
        for index in range(11): Party.objects.create(party_name=f"Aqua Party {index}",phone_number=f"98765{index:05d}")
        response=self.client.get(reverse("parties:index"),{"q":"Aqua"}); self.assertContains(response,"q=Aqua")
    def test_shipping_copies_billing(self):
        form=PartyForm(data=party_data()); self.assertTrue(form.is_valid(),form.errors)
        party=form.save(); self.assertEqual(party.shipping_city,"Chennai"); self.assertEqual(party.full_shipping_address,party.full_billing_address)
    def test_optional_seed_command_is_idempotent(self):
        output=StringIO(); call_command("seed_parties",stdout=output); count=Party.objects.count(); call_command("seed_parties",stdout=output)
        self.assertEqual(Party.objects.count(),count); self.assertGreaterEqual(count,7)


class PartyTradeTotalsTests(TestCase):
    def test_detail_shows_issued_sales_only(self):
        from decimal import Decimal as D

        from apps.accounts.roles import LAB_STAFF, OWNER
        from apps.billing import services as billing
        from apps.billing.models import Document
        from apps.billing.testing import setup_company
        from apps.core import factories
        from apps.core.testing import login_verified, make_staff
        setup_company()
        owner = make_staff(OWNER, "owner")
        party, _ = factories.customer()
        line = [billing.LineData("x", D("1"), D("100"), D("18"))]
        billing.issue(billing.create_draft(Document.Type.INVOICE, party, user=owner, lines=line), owner)
        billing.create_draft(Document.Type.INVOICE, party, user=owner, lines=line)  # draft: not counted
        login_verified(self.client, owner)
        page = self.client.get(reverse("parties:detail", args=[party.pk]))
        self.assertEqual(page.context["trade"]["sales"], D("118.00"))
        self.assertNotContains(page, "not implemented")
        login_verified(self.client, make_staff(LAB_STAFF, "lab"))
        page = self.client.get(reverse("parties:detail", args=[party.pk]))
        self.assertNotContains(page, "Total Sales")
