from django import forms
from .models import Item

class ItemForm(forms.ModelForm):
    class Meta:
        model = Item
        fields = ["sku", "name", "item_type", "category", "hsn_sac", "unit", "tax_rate", "sale_price", "academy_price", "price_includes_tax", "purchase_price", "opening_stock", "reorder_level", "track_inventory", "track_batches", "track_serials", "barcode", "is_active", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}
    def clean_sku(self): return self.cleaned_data["sku"].strip().upper()
    def clean_barcode(self): return self.cleaned_data.get("barcode", "").strip()
    def clean_hsn_sac(self): return self.cleaned_data.get("hsn_sac", "").strip().upper()
    def clean(self):
        cleaned = super().clean()
        if cleaned.get("item_type") != Item.ItemType.PRODUCT:
            cleaned["track_inventory"] = False
            cleaned["opening_stock"] = 0
            cleaned["reorder_level"] = 0
            cleaned["track_batches"] = cleaned["track_serials"] = False
        return cleaned
