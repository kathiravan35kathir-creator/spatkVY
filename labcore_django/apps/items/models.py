from django.core.validators import MinValueValidator
from django.db import models
from apps.core.models import BusinessModel

class Item(BusinessModel):
    class ItemType(models.TextChoices):
        PRODUCT = "product", "Product"
        SERVICE = "service", "Service"
        LAB_TEST = "lab_test", "Laboratory Test Service"
    class Unit(models.TextChoices):
        NOS = "nos", "Numbers"
        UNIT = "unit", "Unit"
        KG = "kg", "Kilogram"
        GRAM = "g", "Gram"
        LITRE = "l", "Litre"
        ML = "ml", "Millilitre"
        BOX = "box", "Box"
        SERVICE = "service", "Service"

    sku = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=180)
    item_type = models.CharField(max_length=16, choices=ItemType.choices, default=ItemType.PRODUCT)
    category = models.CharField(max_length=100, blank=True)
    hsn_sac = models.CharField("HSN / SAC", max_length=12, blank=True)
    unit = models.CharField(max_length=12, choices=Unit.choices, default=Unit.NOS)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=18, validators=[MinValueValidator(0)])
    sale_price = models.DecimalField("Sale / Industry price", max_digits=14, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    academy_price = models.DecimalField("Academy price", max_digits=14, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)],
                                        help_text="Price for academic customers. Leave blank to use the Industry price.")
    purchase_price = models.DecimalField(max_digits=14, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    opening_stock = models.DecimalField(max_digits=14, decimal_places=3, default=0, validators=[MinValueValidator(0)])
    reorder_level = models.DecimalField(max_digits=14, decimal_places=3, default=0, validators=[MinValueValidator(0)])
    price_includes_tax = models.BooleanField("Price includes GST", default=False)
    track_inventory = models.BooleanField(default=True)
    track_batches = models.BooleanField("Track batches and expiry", default=False)
    track_serials = models.BooleanField("Track serial numbers", default=False)
    barcode = models.CharField(max_length=48, blank=True, db_index=True, help_text="Leave blank to use the SKU on labels")
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["name"]), models.Index(fields=["item_type", "is_active"])]

    def __str__(self): return f"{self.sku} - {self.name}"

    def price_for(self, category):
        """Unit price for a customer category (see Party.CustomerCategory)."""
        if category == "academy" and self.academy_price is not None:
            return self.academy_price
        return self.sale_price
