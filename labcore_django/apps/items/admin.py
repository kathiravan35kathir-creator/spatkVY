from django.contrib import admin
from .models import Item
@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ("sku", "name", "item_type", "sale_price", "tax_rate", "is_active")
    list_filter = ("item_type", "track_inventory", "is_active", "is_deleted")
    search_fields = ("sku", "name", "category", "hsn_sac")
