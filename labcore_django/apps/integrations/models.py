"""Payment links, e-invoices (IRN) and e-way bills (PLAN.md §13.7). Staff-only rows; the portal never reads them.

Each row records which provider made it. Rows made by the built-in test provider have test=True and numbers that
start with TEST-, so a test document can never pass for a real one.
"""
from django.db import models

from apps.core.models import BusinessModel


class PaymentLink(BusinessModel):
    class Status(models.TextChoices):
        CREATED = "created", "Waiting for payment"
        PAID = "paid", "Paid"
        CANCELLED = "cancelled", "Cancelled"
        EXPIRED = "expired", "Expired"

    document = models.ForeignKey("billing.Document", on_delete=models.PROTECT, related_name="payment_links")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    provider = models.CharField(max_length=12)
    provider_ref = models.CharField(max_length=80, unique=True)
    url = models.URLField(max_length=300)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CREATED, db_index=True)
    test = models.BooleanField(default=False)
    expires_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    gateway_payment_id = models.CharField(max_length=80, blank=True)
    payment = models.ForeignKey("billing.Payment", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Payment link {self.provider_ref}"


class EInvoice(BusinessModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Generated"
        CANCELLED = "cancelled", "Cancelled"

    document = models.OneToOneField("billing.Document", on_delete=models.PROTECT, related_name="einvoice")
    irn = models.CharField("IRN", max_length=80, unique=True)
    ack_no = models.CharField(max_length=30)
    ack_date = models.DateTimeField()
    signed_qr = models.TextField(blank=True)
    provider = models.CharField(max_length=12)
    test = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)
    payload = models.JSONField(default=dict, blank=True, help_text="What was sent (schema INV-01)")

    def __str__(self):
        return self.irn


class EWayBill(BusinessModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Generated"
        CANCELLED = "cancelled", "Cancelled"

    class Mode(models.TextChoices):
        ROAD = "1", "Road"
        RAIL = "2", "Rail"
        AIR = "3", "Air"
        SHIP = "4", "Ship"

    document = models.ForeignKey("billing.Document", on_delete=models.PROTECT, related_name="eway_bills")
    number = models.CharField(max_length=30, unique=True)
    generated_at = models.DateTimeField()
    valid_until = models.DateTimeField(null=True, blank=True)
    mode = models.CharField(max_length=1, choices=Mode.choices, default=Mode.ROAD)
    vehicle_no = models.CharField(max_length=15, blank=True)
    transporter_id = models.CharField("Transporter GSTIN / ID", max_length=15, blank=True)
    distance_km = models.PositiveIntegerField(default=0)
    provider = models.CharField(max_length=12)
    test = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    cancel_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-generated_at"]

    def __str__(self):
        return self.number
