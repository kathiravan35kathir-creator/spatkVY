"""Stock (PLAN.md §13.5): godowns, batches, serial numbers and append-only stock movements.

Only product items with track_inventory move stock. Stock is never posted to the ledger (purchases are already
expensed); its value is a report. Movements are never edited or deleted: a cancellation writes reversing rows.
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import BusinessModel

ZERO = Decimal("0")


class Godown(BusinessModel):
    name = models.CharField(max_length=80, unique=True)
    address = models.CharField(max_length=300, blank=True)
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_default", "name"]
        constraints = [models.UniqueConstraint(fields=["is_default"], condition=Q(is_default=True), name="stock_one_default_godown")]

    def __str__(self):
        return self.name


class Batch(BusinessModel):
    item = models.ForeignKey("items.Item", on_delete=models.PROTECT, related_name="batches")
    number = models.CharField("Batch no.", max_length=40)
    mfg_date = models.DateField("Manufactured", null=True, blank=True)
    expiry_date = models.DateField("Expiry", null=True, blank=True, db_index=True)
    mrp = models.DecimalField("MRP", max_digits=14, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ["expiry_date", "number"]
        constraints = [models.UniqueConstraint(fields=["item", "number"], name="stock_batch_once_per_item")]

    def __str__(self):
        return f"{self.number}{f' (exp {self.expiry_date:%d/%m/%Y})' if self.expiry_date else ''}"


class SerialNumber(BusinessModel):
    class Status(models.TextChoices):
        IN_STOCK = "in_stock", "In stock"
        SOLD = "sold", "Sold"
        RETURNED = "returned", "Returned to supplier"
        SCRAPPED = "scrapped", "Scrapped"

    item = models.ForeignKey("items.Item", on_delete=models.PROTECT, related_name="serials")
    serial = models.CharField(max_length=60)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.IN_STOCK, db_index=True)
    godown = models.ForeignKey(Godown, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    document = models.ForeignKey("billing.Document", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                 help_text="Invoice it was sold on")
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["item", "serial"]
        constraints = [models.UniqueConstraint(fields=["item", "serial"], name="stock_serial_once_per_item")]

    def __str__(self):
        return self.serial


class Movement(models.Model):
    class Kind(models.TextChoices):
        OPENING = "opening", "Opening stock"
        PURCHASE = "purchase", "Purchase"
        PURCHASE_RETURN = "purchase_return", "Purchase return"
        SALE = "sale", "Sale"
        SALE_RETURN = "sale_return", "Sale return (credit note)"
        CHALLAN = "challan", "Delivery challan"
        ADJUSTMENT = "adjustment", "Adjustment"
        TRANSFER = "transfer", "Godown transfer"
        REVERSAL = "reversal", "Cancelled (reversal)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey("items.Item", on_delete=models.PROTECT, related_name="stock_movements")
    godown = models.ForeignKey(Godown, on_delete=models.PROTECT, related_name="movements")
    batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="movements")
    date = models.DateField(db_index=True)
    qty = models.DecimalField(max_digits=14, decimal_places=3, help_text="Positive = in, negative = out")
    rate = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO, help_text="Cost or price per unit")
    kind = models.CharField(max_length=16, choices=Kind.choices, db_index=True)
    source_type = models.CharField(max_length=30, blank=True, db_index=True)
    source_id = models.UUIDField(null=True, blank=True, db_index=True)
    reference = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=200, blank=True)
    reverses = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["date", "created_at"]
        permissions = [("adjust_stock", "Can adjust stock and post opening stock")]

    def __str__(self):
        return f"{self.get_kind_display()} {self.item_id} {self.qty}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Stock movements are append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Stock movements are append-only.")
