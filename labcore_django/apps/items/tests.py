from apps.core.testing import login_verified
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from .forms import ItemForm
from .models import Item

class ItemTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("owner", "owner@example.com", "StrongPass123!")
        login_verified(self.client, self.user)
        self.item = Item.objects.create(sku="CHM-001", name="Sulphuric Acid", item_type="product", sale_price=500, created_by=self.user, updated_by=self.user)

    def test_item_list_and_detail(self):
        self.assertContains(self.client.get(reverse("items:index")), "Sulphuric Acid")
        self.assertEqual(self.client.get(reverse("items:detail", args=[self.item.pk])).status_code, 200)

    def test_create_service_disables_stock(self):
        response = self.client.post(reverse("items:add"), {"sku":"LAB-001", "name":"Water Test", "item_type":"lab_test", "category":"Testing", "hsn_sac":"998346", "unit":"service", "tax_rate":"18", "sale_price":"900", "purchase_price":"0", "opening_stock":"10", "reorder_level":"2", "track_inventory":"on", "is_active":"on", "description":""})
        self.assertEqual(response.status_code, 302)
        service = Item.objects.get(sku="LAB-001")
        self.assertFalse(service.track_inventory)
        self.assertEqual(service.opening_stock, 0)

    def test_negative_price_is_rejected(self):
        form = ItemForm(data={"sku":"BAD-001", "name":"Bad Item", "item_type":"product", "unit":"nos", "tax_rate":"18", "sale_price":"-1", "purchase_price":"0", "opening_stock":"0", "reorder_level":"0", "track_inventory":True, "is_active":True})
        self.assertFalse(form.is_valid())
        self.assertIn("sale_price", form.errors)

    def test_delete_is_soft_delete(self):
        self.client.post(reverse("items:delete", args=[self.item.pk]))
        self.item.refresh_from_db()
        self.assertTrue(self.item.is_deleted)
        self.assertFalse(self.item.is_active)
