"""SparkVy Billing: quotations, proformas, tax invoices, credit notes, receipts.

Amounts are computed ONLY by apps.gst.engine (via billing.services) and posted ONLY by
apps.ledger.services. Every row is customer-owned, so the portal's RLS policies apply.
"""
from decimal import Decimal

from django.db import models
from django.db.models import Q
from django.urls import reverse

from apps.core.models import CustomerOwnedModel

ZERO = Decimal("0.00")


def money_field(**kwargs):
    return models.DecimalField(max_digits=14, decimal_places=2, default=ZERO, **kwargs)


class Document(CustomerOwnedModel):
    class Type(models.TextChoices):
        QUOTATION = "quotation", "Quotation"
        PROFORMA = "proforma", "Proforma invoice"
        INVOICE = "invoice", "Tax invoice"
        CREDIT_NOTE = "credit_note", "Credit note"
        SALE_ORDER = "sale_order", "Sale order"
        DELIVERY_CHALLAN = "challan", "Delivery challan"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ISSUED = "issued", "Issued"
        PARTLY_PAID = "partly_paid", "Partly paid"
        PAID = "paid", "Paid"
        CONVERTED = "converted", "Converted"
        CANCELLED = "cancelled", "Cancelled"

    PREFIXES = {Type.QUOTATION: "QT", Type.PROFORMA: "PI", Type.CREDIT_NOTE: "CN", Type.SALE_ORDER: "SO", Type.DELIVERY_CHALLAN: "DC"}  # invoice: CompanyProfile.invoice_prefix
    POSTS_TO_LEDGER = {Type.INVOICE, Type.CREDIT_NOTE}

    doc_type = models.CharField(max_length=12, choices=Type.choices, db_index=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True)
    number = models.CharField(max_length=30, null=True, blank=True, help_text="Given when the document is issued")
    fy_code = models.CharField(max_length=5, blank=True)
    date = models.DateField(db_index=True)
    due_date = models.DateField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    # Customer snapshot, frozen at issue
    party_name = models.CharField(max_length=180)
    party_gstin = models.CharField("Customer GSTIN", max_length=15, blank=True)
    party_address = models.TextField(blank=True)
    party_state = models.CharField(max_length=2, blank=True)
    customer_category = models.CharField(max_length=10, blank=True)
    contact_name = models.CharField(max_length=120, blank=True)
    contact_phone = models.CharField(max_length=15, blank=True)
    contact_email = models.EmailField(blank=True)
    # Tax
    supplier_state = models.CharField(max_length=2)
    place_of_supply = models.CharField(max_length=2)
    is_interstate = models.BooleanField(default=False)
    tax_applicable = models.BooleanField(default=True, help_text="False = bill of supply")
    reverse_charge = models.BooleanField(default=False)
    price_includes_tax = models.BooleanField(default=False)
    # Totals (written by billing.services.recalculate only)
    subtotal = money_field()
    line_discount = money_field()
    bill_discount = money_field()
    taxable = money_field()
    cgst = money_field()
    sgst = money_field()
    igst = money_field()
    round_off = money_field()
    total = money_field()
    amount_paid = money_field()
    amount_credited = money_field()
    balance_due = money_field()
    # Links
    sample_request = models.ForeignKey("intake.SampleRequest", null=True, blank=True, on_delete=models.PROTECT, related_name="billing_documents")
    converted_from = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="conversions")
    original_invoice = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="credit_notes")
    voucher = models.OneToOneField("ledger.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    # Text
    customer_reference = models.CharField("Customer PO / reference", max_length=120, blank=True)
    reason = models.CharField(max_length=200, blank=True, help_text="Credit notes: why")
    terms = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    issued_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-created_at"]
        indexes = [models.Index(fields=["customer", "date"]), models.Index(fields=["doc_type", "status", "date"])]
        constraints = [models.UniqueConstraint(fields=["doc_type", "number"], condition=Q(number__isnull=False), name="billing_unique_number")]
        permissions = [
            ("issue_document", "Can issue and convert billing documents"),
            ("cancel_document", "Can cancel issued billing documents"),
            ("view_reports", "Can view billing, accounting and GST reports"),
        ]

    def __str__(self):
        return f"{self.get_doc_type_display()} {self.number or '(draft)'}"

    def get_absolute_url(self):
        return reverse("billing:doc", args=[self.pk])

    @property
    def is_draft(self):
        return self.status == self.Status.DRAFT

    @property
    def is_open(self):
        return self.status in (self.Status.ISSUED, self.Status.PARTLY_PAID)

    @property
    def title(self):
        if self.doc_type == self.Type.INVOICE and not self.tax_applicable:
            return "Bill of supply"
        return self.get_doc_type_display()

    @property
    def tax(self):
        return self.cgst + self.sgst + self.igst


class Line(CustomerOwnedModel):
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField(default=0)
    item = models.ForeignKey("items.Item", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    test_job = models.ForeignKey("lab.TestJob", null=True, blank=True, on_delete=models.PROTECT, related_name="billing_lines")
    description = models.CharField(max_length=300)
    sac_hsn = models.CharField("SAC / HSN", max_length=12, blank=True)
    qty = models.DecimalField(max_digits=14, decimal_places=3, default=Decimal("1"))
    unit = models.CharField(max_length=12, default="nos")
    rate = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    discount_pct = models.DecimalField(max_digits=5, decimal_places=2, default=ZERO)
    discount_amount = money_field()
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("18"))
    taxable = money_field()
    cgst = money_field()
    sgst = money_field()
    igst = money_field()
    total = money_field()
    bills_job = models.BooleanField(default=False, editable=False,
                                    help_text="True while this line is on an issued, not cancelled invoice")

    class Meta:
        ordering = ["position", "created_at"]
        constraints = [models.UniqueConstraint(fields=["test_job"], condition=Q(bills_job=True), name="billing_job_billed_once")]

    def __str__(self):
        return self.description

    @property
    def tax(self):
        return self.cgst + self.sgst + self.igst


class Payment(CustomerOwnedModel):
    class Mode(models.TextChoices):
        UPI = "upi", "UPI"
        BANK = "bank", "Bank transfer / NEFT"
        CASH = "cash", "Cash"
        CHEQUE = "cheque", "Cheque"
        CARD = "card", "Card"

    class Status(models.TextChoices):
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=30, unique=True)
    fy_code = models.CharField(max_length=5)
    date = models.DateField(db_index=True)
    mode = models.CharField(max_length=8, choices=Mode.choices, default=Mode.UPI)
    account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+", help_text="Cash or bank account the money went into")
    amount = money_field(help_text="Money actually received")
    tds_amount = money_field(help_text="TDS deducted by the customer")
    reference = models.CharField("Transaction / UTR no.", max_length=60, blank=True)
    cheque_no = models.CharField(max_length=20, blank=True)
    cheque_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED)
    sample_request = models.ForeignKey("intake.SampleRequest", null=True, blank=True, on_delete=models.PROTECT, related_name="payments")
    slip = models.ForeignKey("files.StoredFile", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    voucher = models.OneToOneField("ledger.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    notes = models.TextField(blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-created_at"]
        indexes = [models.Index(fields=["customer", "date"])]
        permissions = [("verify_payment", "Can verify payments declared by customers")]

    def __str__(self):
        return f"Receipt {self.number}"

    def get_absolute_url(self):
        return reverse("billing:payment", args=[self.pk])

    @property
    def credited(self):
        """What this receipt settles: cash received + TDS deducted."""
        return self.amount + self.tds_amount

    @property
    def allocated(self):
        return sum((a.amount for a in self.allocations.all()), ZERO)

    @property
    def unallocated(self):
        return self.credited - self.allocated


class Allocation(CustomerOwnedModel):
    """Part of a receipt applied to one invoice."""
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="allocations")
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="allocations")
    amount = money_field()
    date = models.DateField()
    voucher = models.OneToOneField("ledger.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                   help_text="Adjustment voucher when an advance is applied later")

    class Meta:
        ordering = ["date", "created_at"]
        constraints = [models.CheckConstraint(name="billing_allocation_positive", condition=Q(amount__gt=0))]


class Share(CustomerOwnedModel):
    """A link sent to the customer for one issued document's PDF (WhatsApp / email)."""
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="shares")
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    pdf = models.ForeignKey("files.StoredFile", on_delete=models.PROTECT, related_name="+")
    channel = models.CharField(max_length=10)
    sent_to = models.CharField(max_length=120, blank=True)
    expires_at = models.DateTimeField()
    opened_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
