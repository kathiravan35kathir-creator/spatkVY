"""Cash and bank (PLAN.md §13.3): transfers between accounts, opening balances, and the cheque register.

Cash and bank accounts themselves are ledger.Account rows (kind cash / bank). Staff-only. Every money movement is
posted only through apps.ledger.services.post; cancelling posts a reversal and keeps the number.
"""
from decimal import Decimal

from django.db import models
from django.db.models import Q
from django.urls import reverse

from apps.core.models import BusinessModel

ZERO = Decimal("0.00")


class Transfer(BusinessModel):
    class Status(models.TextChoices):
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=30, unique=True)
    fy_code = models.CharField(max_length=5, blank=True)
    date = models.DateField(db_index=True)
    from_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    to_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reference = models.CharField("Reference / cheque no.", max_length=60, blank=True)
    notes = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED, db_index=True)
    voucher = models.OneToOneField("ledger.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-created_at"]
        permissions = [("cancel_transfer", "Can cancel cash and bank transfers")]

    def __str__(self):
        return f"Transfer {self.number}"

    @property
    def kind_label(self):
        kinds = (self.from_account.kind, self.to_account.kind)
        return {("bank", "cash"): "Cash withdrawal", ("cash", "bank"): "Cash deposit"}.get(kinds, "Transfer")


class OpeningBalance(BusinessModel):
    """What an account or party stood at when SparkVy's books started. Replacing one reverses the old entry."""

    class Side(models.TextChoices):
        DEBIT = "debit", "We have / they owe us"
        CREDIT = "credit", "We owe / overdraft"

    account = models.ForeignKey("ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    party = models.ForeignKey("parties.Party", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    side = models.CharField(max_length=6, choices=Side.choices, default=Side.DEBIT)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    date = models.DateField()
    is_current = models.BooleanField(default=True)
    voucher = models.OneToOneField("ledger.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-created_at"]
        permissions = [("set_opening", "Can post opening balances")]
        constraints = [
            models.CheckConstraint(name="cash_bank_opening_one_target",
                                   condition=Q(account__isnull=False, party__isnull=True) | Q(account__isnull=True, party__isnull=False)),
            models.UniqueConstraint(fields=["account"], condition=Q(is_current=True, account__isnull=False), name="cash_bank_one_opening_per_account"),
            models.UniqueConstraint(fields=["party"], condition=Q(is_current=True, party__isnull=False), name="cash_bank_one_opening_per_party"),
        ]

    def __str__(self):
        return f"Opening {self.account or self.party}: {self.side} {self.amount}"


class ChequeStatus(BusinessModel):
    """Clearing status of a cheque recorded on a receipt, a payment out or an expense."""

    class Source(models.TextChoices):
        RECEIPT = "receipt", "Received (receipt)"
        PAYMENT = "payment", "Issued (payment out)"
        EXPENSE = "expense", "Issued (expense)"

    class Status(models.TextChoices):
        PENDING = "pending", "Not yet cleared"
        CLEARED = "cleared", "Cleared"
        BOUNCED = "bounced", "Bounced"

    source = models.CharField(max_length=8, choices=Source.choices)
    source_id = models.UUIDField()
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    cleared_on = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "source_id"], name="cash_bank_one_status_per_cheque")]

    def __str__(self):
        return f"{self.source} {self.source_id}: {self.status}"
