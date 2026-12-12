"""Double-entry ledger. Users never see debits and credits; every posted document writes here.

Write rows ONLY through apps.ledger.services.post(). Entries are append-only, and a PostgreSQL
constraint trigger (migration 0002) refuses to COMMIT any voucher whose debits differ from its credits.
"""
import datetime
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import BusinessModel


class FinancialYear(models.Model):
    """April–March. `locked_until`: nothing dated on or before it can be posted, edited or cancelled."""
    code = models.CharField(max_length=5, unique=True, help_text="e.g. 26-27")
    start_date = models.DateField()
    end_date = models.DateField()
    locked_until = models.DateField(null=True, blank=True)
    locked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    locked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-start_date"]
        permissions = [("lock_period", "Can lock accounting periods")]

    def __str__(self):
        return f"FY {self.start_date.year}-{self.end_date.year % 100:02d}"

    @staticmethod
    def bounds(day: datetime.date):
        start_year = day.year if day.month >= 4 else day.year - 1
        return datetime.date(start_year, 4, 1), datetime.date(start_year + 1, 3, 31)

    @classmethod
    def for_date(cls, day: datetime.date) -> "FinancialYear":
        start, end = cls.bounds(day)
        code = f"{start.year % 100:02d}-{end.year % 100:02d}"
        fy, _ = cls.objects.get_or_create(code=code, defaults={"start_date": start, "end_date": end})
        return fy

    def is_locked(self, day: datetime.date) -> bool:
        return bool(self.locked_until and day <= self.locked_until)


class Account(BusinessModel):
    class Group(models.TextChoices):
        ASSET = "asset", "Asset"
        LIABILITY = "liability", "Liability"
        INCOME = "income", "Income"
        EXPENSE = "expense", "Expense"
        EQUITY = "equity", "Capital"

    class Kind(models.TextChoices):
        CASH = "cash", "Cash"
        BANK = "bank", "Bank"
        DEBTORS = "debtors", "Sundry debtors"
        TDS = "tds_receivable", "TDS receivable"
        ADVANCES = "advances", "Customer advances"
        CGST = "output_cgst", "Output CGST"
        SGST = "output_sgst", "Output SGST"
        IGST = "output_igst", "Output IGST"
        INCOME = "income", "Income"
        ROUND_OFF = "round_off", "Round off"
        # Purchases (PLAN §13.1)
        CREDITORS = "creditors", "Sundry creditors"
        INPUT_CGST = "input_cgst", "Input CGST"
        INPUT_SGST = "input_sgst", "Input SGST"
        INPUT_IGST = "input_igst", "Input IGST"
        SUPPLIER_ADVANCES = "supplier_adv", "Supplier advances"
        RCM_PAYABLE = "rcm_payable", "RCM tax payable"
        TDS_PAYABLE = "tds_payable", "TDS payable"
        PURCHASES = "purchases", "Purchases"
        OPENING = "opening", "Opening balances"
        OTHER = "other", "Other"

    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=120)
    group = models.CharField(max_length=10, choices=Group.choices)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.OTHER, db_index=True)
    is_system = models.BooleanField(default=False, help_text="Used by automatic postings; cannot be removed")
    bank_name = models.CharField(max_length=120, blank=True)
    account_number = models.CharField(max_length=30, blank=True)
    ifsc = models.CharField("IFSC", max_length=11, blank=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.name}"

    @property
    def debit_normal(self):
        return self.group in (self.Group.ASSET, self.Group.EXPENSE)


class Voucher(models.Model):
    class Type(models.TextChoices):
        INVOICE = "invoice", "Sales invoice"
        CREDIT_NOTE = "credit_note", "Credit note"
        RECEIPT = "receipt", "Receipt"
        ADJUSTMENT = "adjustment", "Advance adjustment"
        REVERSAL = "reversal", "Cancellation"
        JOURNAL = "journal", "Journal"
        PURCHASE = "purchase", "Purchase bill"
        DEBIT_NOTE = "debit_note", "Purchase return"
        PAYMENT = "payment", "Payment out"
        EXPENSE = "expense", "Expense"
        OTHER_INCOME = "other_income", "Other income"
        CONTRA = "contra", "Transfer"
        OPENING = "opening", "Opening balance"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    fy = models.ForeignKey(FinancialYear, on_delete=models.PROTECT, related_name="vouchers")
    voucher_type = models.CharField(max_length=12, choices=Type.choices)
    date = models.DateField(db_index=True)
    reference = models.CharField(max_length=40, blank=True, help_text="Document number")
    source_type = models.CharField(max_length=40, blank=True)
    source_id = models.CharField(max_length=40, blank=True)
    narration = models.CharField(max_length=255, blank=True)
    reverses = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["date", "created_at"]
        indexes = [models.Index(fields=["source_type", "source_id"])]

    def __str__(self):
        return f"{self.get_voucher_type_display()} {self.reference} {self.date:%d-%m-%Y}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise RuntimeError("Vouchers are append-only; post a reversal instead")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("Vouchers are append-only; post a reversal instead")


class Entry(models.Model):
    voucher = models.ForeignKey(Voucher, on_delete=models.PROTECT, related_name="entries")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="entries")
    party = models.ForeignKey("parties.Party", null=True, blank=True, on_delete=models.PROTECT, related_name="ledger_entries")
    debit = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    credit = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["voucher__date", "voucher__created_at", "position"]
        indexes = [models.Index(fields=["account", "voucher"]), models.Index(fields=["party", "account"])]
        constraints = [
            models.CheckConstraint(name="ledger_entry_one_side_positive",
                                   condition=(Q(debit__gt=0, credit=0) | Q(credit__gt=0, debit=0))),
        ]

    def __str__(self):
        return f"{self.account.code} Dr {self.debit} Cr {self.credit}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise RuntimeError("Ledger entries are append-only")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("Ledger entries are append-only")
