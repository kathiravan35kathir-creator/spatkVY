"""Purchases: supplier bills, purchase returns (debit notes) and Payment-Out (PLAN.md §13.1).

Supplier-side records are staff-only (no customer_id; the portal never reads them). Amounts come only from
apps.gst.engine through purchases.services, and only apps.ledger.services.post writes the books. Posted rows are
never deleted: cancelling keeps the number and posts a reversal.
"""
from decimal import Decimal

from django.db import models
from django.db.models import Q
from django.urls import reverse

from apps.core.models import BusinessModel

ZERO = Decimal("0.00")


def money_field(**kwargs):
    return models.DecimalField(max_digits=14, decimal_places=2, default=ZERO, **kwargs)


class Bill(BusinessModel):
    class Type(models.TextChoices):
        BILL = "bill", "Purchase bill"
        RETURN = "return", "Purchase return"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        POSTED = "posted", "Unpaid"
        PARTLY_PAID = "partly_paid", "Partly paid"
        PAID = "paid", "Paid"
        CANCELLED = "cancelled", "Cancelled"

    PREFIXES = {Type.BILL: "PB", Type.RETURN: "DN"}

    doc_type = models.CharField(max_length=8, choices=Type.choices, default=Type.BILL, db_index=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True)
    number = models.CharField(max_length=30, null=True, blank=True, help_text="Our number, given when posted")
    fy_code = models.CharField(max_length=5, blank=True)
    supplier = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="purchase_bills")
    supplier_invoice_no = models.CharField("Supplier's bill no.", max_length=40, blank=True)
    date = models.DateField("Bill date", db_index=True)
    due_date = models.DateField(null=True, blank=True)
    # Supplier snapshot, frozen when posted
    party_name = models.CharField(max_length=180)
    party_gstin = models.CharField("Supplier GSTIN", max_length=15, blank=True)
    party_address = models.TextField(blank=True)
    party_state = models.CharField(max_length=2, blank=True)
    # Tax
    company_state = models.CharField(max_length=2)
    is_interstate = models.BooleanField(default=False)
    tax_applicable = models.BooleanField(default=True, help_text="False = supplier is not registered / bill of supply")
    reverse_charge = models.BooleanField(default=False, help_text="We pay the GST to the government, not the supplier")
    itc_eligible = models.BooleanField("Claim input tax credit", default=True)
    price_includes_tax = models.BooleanField(default=False)
    # Totals (purchases.services.recalculate only)
    subtotal = money_field()
    line_discount = money_field()
    bill_discount = money_field()
    taxable = money_field()
    cgst = money_field()
    sgst = money_field()
    igst = money_field()
    round_off = money_field()
    total = money_field(help_text="Payable to the supplier (excludes reverse-charge tax)")
    amount_paid = money_field()
    amount_returned = money_field()
    balance_due = money_field()
    original_bill = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="returns")
    voucher = models.OneToOneField("ledger.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    attachment = models.ForeignKey("files.StoredFile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                   help_text="Scan or PDF of the supplier's bill")
    reason = models.CharField(max_length=200, blank=True, help_text="Returns: why")
    notes = models.TextField(blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-created_at"]
        indexes = [models.Index(fields=["supplier", "date"]), models.Index(fields=["doc_type", "status", "date"])]
        constraints = [
            models.UniqueConstraint(fields=["doc_type", "number"], condition=Q(number__isnull=False), name="purchases_unique_number"),
            models.UniqueConstraint(fields=["supplier", "doc_type", "supplier_invoice_no"],
                                    condition=~Q(supplier_invoice_no="") & ~Q(status__in=["draft", "cancelled"]),
                                    name="purchases_supplier_bill_once"),
        ]
        permissions = [
            ("post_bill", "Can post purchase bills and returns"),
            ("cancel_bill", "Can cancel posted purchase bills and returns"),
        ]

    def __str__(self):
        return f"{self.get_doc_type_display()} {self.number or '(draft)'}"

    def get_absolute_url(self):
        return reverse("purchases:bill", args=[self.pk])

    @property
    def is_draft(self):
        return self.status == self.Status.DRAFT

    @property
    def is_open(self):
        return self.doc_type == self.Type.BILL and self.status in (self.Status.POSTED, self.Status.PARTLY_PAID)

    @property
    def tax(self):
        return self.cgst + self.sgst + self.igst

    @property
    def itc(self):
        """Input tax credit this bill gives (negative for a return)."""
        if not self.itc_eligible or self.status in (self.Status.DRAFT, self.Status.CANCELLED):
            return ZERO
        return -self.tax if self.doc_type == self.Type.RETURN else self.tax


class BillLine(BusinessModel):
    bill = models.ForeignKey(Bill, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField(default=0)
    item = models.ForeignKey("items.Item", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    description = models.CharField(max_length=300)
    sac_hsn = models.CharField("HSN / SAC", max_length=12, blank=True)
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

    class Meta:
        ordering = ["position", "created_at"]

    def __str__(self):
        return self.description

    @property
    def tax(self):
        return self.cgst + self.sgst + self.igst


class SupplierPayment(BusinessModel):
    class Mode(models.TextChoices):
        UPI = "upi", "UPI"
        BANK = "bank", "Bank transfer / NEFT"
        CHEQUE = "cheque", "Cheque"
        CASH = "cash", "Cash"
        CARD = "card", "Card"

    class Status(models.TextChoices):
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=30, unique=True)
    fy_code = models.CharField(max_length=5, blank=True)
    supplier = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="supplier_payments")
    date = models.DateField(db_index=True)
    mode = models.CharField(max_length=8, choices=Mode.choices, default=Mode.BANK)
    account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+", help_text="Paid from")
    amount = money_field(help_text="Money that left our account")
    tds_amount = money_field(help_text="TDS we deducted and will deposit")
    reference = models.CharField("UPI / UTR / transaction no.", max_length=60, blank=True)
    cheque_no = models.CharField(max_length=20, blank=True)
    cheque_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED, db_index=True)
    voucher = models.OneToOneField("ledger.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-number"]

    def __str__(self):
        return f"Payment {self.number}"

    def get_absolute_url(self):
        return reverse("purchases:payment", args=[self.pk])

    @property
    def settled(self):
        return self.amount + self.tds_amount

    @property
    def allocated(self):
        return sum((a.amount for a in self.allocations.all()), ZERO)

    @property
    def unallocated(self):
        if self.status != self.Status.POSTED:
            return ZERO
        return self.settled - self.allocated


class SupplierAllocation(BusinessModel):
    payment = models.ForeignKey(SupplierPayment, on_delete=models.PROTECT, related_name="allocations")
    bill = models.ForeignKey(Bill, on_delete=models.PROTECT, related_name="allocations")
    amount = money_field()
    date = models.DateField()
    voucher = models.OneToOneField("ledger.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                   help_text="Set when an advance is applied later")

    class Meta:
        ordering = ["date", "created_at"]

    def __str__(self):
        return f"{self.payment.number} → {self.bill.number}: {self.amount}"
