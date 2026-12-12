"""Expenses and other income (PLAN.md §13.2).

An expense is money paid out for running the lab (rent, power, salaries, repairs…), optionally with GST from a
registered supplier; an other-income entry is money received that is not a sale (interest, refunds, grants).
Each category is its own ledger account, so the P&L shows them line by line. Staff-only, never customer-owned.
Amounts come from apps.gst.engine; only apps.ledger.services.post writes the books; cancelling reverses.
"""
from decimal import Decimal

from django.db import models
from django.urls import reverse

from apps.core.models import BusinessModel

ZERO = Decimal("0.00")


def money_field(**kwargs):
    return models.DecimalField(max_digits=14, decimal_places=2, default=ZERO, **kwargs)


class Category(BusinessModel):
    class Kind(models.TextChoices):
        EXPENSE = "expense", "Expense"
        INCOME = "income", "Other income"

    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.EXPENSE, db_index=True)
    name = models.CharField(max_length=80)
    account = models.OneToOneField("ledger.Account", on_delete=models.PROTECT, related_name="expense_category")
    default_gst_rate = models.DecimalField("Usual GST rate", max_digits=5, decimal_places=2, default=ZERO)
    hsn_sac = models.CharField("HSN / SAC", max_length=12, blank=True)

    class Meta:
        ordering = ["kind", "name"]
        verbose_name_plural = "categories"
        constraints = [models.UniqueConstraint(fields=["kind", "name"], name="expenses_category_unique_name")]

    def __str__(self):
        return self.name


class Expense(BusinessModel):
    Kind = Category.Kind

    class Status(models.TextChoices):
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"

    class Mode(models.TextChoices):
        CASH = "cash", "Cash"
        UPI = "upi", "UPI"
        BANK = "bank", "Bank transfer / NEFT"
        CHEQUE = "cheque", "Cheque"
        CARD = "card", "Card"

    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.EXPENSE, db_index=True)
    number = models.CharField(max_length=30, unique=True)
    fy_code = models.CharField(max_length=5, blank=True)
    date = models.DateField(db_index=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="entries")
    party = models.ForeignKey("parties.Party", null=True, blank=True, on_delete=models.PROTECT, related_name="expenses",
                              help_text="Optional: who was paid, or who paid us")
    payee_name = models.CharField("Paid to / received from", max_length=180, blank=True)
    description = models.CharField(max_length=300, blank=True)
    bill_no = models.CharField("Bill / receipt no.", max_length=40, blank=True)
    # Tax (expenses only)
    supplier_gstin = models.CharField("Supplier GSTIN", max_length=15, blank=True)
    supplier_state = models.CharField(max_length=2, blank=True)
    is_interstate = models.BooleanField(default=False)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=ZERO)
    amount_includes_tax = models.BooleanField(default=False)
    itc_eligible = models.BooleanField("Claim input tax credit", default=True)
    taxable = money_field()
    cgst = money_field()
    sgst = money_field()
    igst = money_field()
    round_off = money_field()
    total = money_field()
    # Money
    mode = models.CharField(max_length=8, choices=Mode.choices, default=Mode.CASH)
    account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+", help_text="Cash or bank account")
    reference = models.CharField("UPI / UTR / cheque no.", max_length=60, blank=True)
    attachment = models.ForeignKey("files.StoredFile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED, db_index=True)
    voucher = models.OneToOneField("ledger.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-created_at"]
        indexes = [models.Index(fields=["kind", "date"]), models.Index(fields=["category", "date"])]
        permissions = [("cancel_expense", "Can cancel expenses and other income")]

    def __str__(self):
        return f"{self.get_kind_display()} {self.number}"

    def get_absolute_url(self):
        return reverse("expenses:detail", args=[self.pk])

    @property
    def tax(self):
        return self.cgst + self.sgst + self.igst

    @property
    def itc(self):
        if self.kind != self.Kind.EXPENSE or not self.itc_eligible or self.status != self.Status.POSTED:
            return ZERO
        return self.tax
