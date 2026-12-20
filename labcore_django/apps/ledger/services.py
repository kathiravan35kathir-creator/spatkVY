"""Posting to the ledger. The only code that creates Voucher and Entry rows."""
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import DecimalField, F, Sum, Value
from django.db.models.functions import Coalesce

from .models import Account, Entry, FinancialYear, Voucher

ZERO = Decimal("0.00")


class LedgerError(ValueError):
    pass


class PeriodLocked(LedgerError):
    pass


@dataclass
class Line:
    account: Account
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    party: object = None


def system_account(kind: str) -> Account:
    account = Account.objects.filter(kind=kind, is_system=True, is_deleted=False).order_by("code").first()
    if not account:
        raise LedgerError(f"System account '{kind}' is missing. Run migrations to seed the chart of accounts.")
    return account


def ensure_open(day):
    fy = FinancialYear.for_date(day)
    if fy.is_locked(day):
        raise PeriodLocked(f"The books are locked up to {fy.locked_until:%d-%m-%Y}. Ask the owner to unlock the period first.")
    return fy


def post(voucher_type, date, lines, *, reference="", source=None, narration="", user=None) -> Voucher:
    """Write one balanced voucher. Zero lines are dropped; a negative amount moves to the other side."""
    clean = []
    for line in lines:
        debit, credit = Decimal(line.debit or 0), Decimal(line.credit or 0)
        net = debit - credit
        if net == 0:
            continue
        clean.append(Line(line.account, net if net > 0 else ZERO, -net if net < 0 else ZERO, line.party))
    if not clean:
        raise LedgerError("Nothing to post.")
    total_debit = sum(l.debit for l in clean)
    total_credit = sum(l.credit for l in clean)
    if total_debit != total_credit:
        raise LedgerError(f"Unbalanced voucher: debit {total_debit} ≠ credit {total_credit}.")
    with transaction.atomic():
        fy = ensure_open(date)
        voucher = Voucher.objects.create(
            fy=fy, voucher_type=voucher_type, date=date, reference=reference[:40], narration=narration[:255], created_by=user,
            source_type=f"{source._meta.app_label}.{source._meta.model_name}" if source is not None else "",
            source_id=str(source.pk) if source is not None else "",
        )
        Entry.objects.bulk_create([
            Entry(voucher=voucher, account=l.account, party=l.party, debit=l.debit, credit=l.credit, position=i)
            for i, l in enumerate(clean)
        ])
    return voucher


def reverse(voucher: Voucher, date, *, user=None, narration="") -> Voucher:
    """Cancel a voucher by posting its mirror image. The original stays."""
    if hasattr(voucher, "reversed_by"):
        raise LedgerError("This voucher is already reversed.")
    ensure_open(voucher.date)
    lines = [Line(e.account, e.credit, e.debit, e.party) for e in voucher.entries.select_related("account", "party")]
    with transaction.atomic():
        fy = ensure_open(date)
        mirror = Voucher.objects.create(
            fy=fy, voucher_type=Voucher.Type.REVERSAL, date=date, reference=voucher.reference, created_by=user,
            source_type=voucher.source_type, source_id=voucher.source_id, reverses=voucher,
            narration=(narration or f"Cancellation of {voucher.reference}")[:255],
        )
        Entry.objects.bulk_create([
            Entry(voucher=mirror, account=l.account, party=l.party, debit=l.debit, credit=l.credit, position=i)
            for i, l in enumerate(lines)
        ])
    return mirror


def _sum(qs):
    money = DecimalField(max_digits=14, decimal_places=2)
    return qs.aggregate(d=Coalesce(Sum("debit"), Value(ZERO), output_field=money),
                        c=Coalesce(Sum("credit"), Value(ZERO), output_field=money))


def debit_credit_by_account(*, upto=None) -> dict:
    """{account_id: (debit total, credit total)} for every account, in one query."""
    qs = Entry.objects.all()
    if upto:
        qs = qs.filter(voucher__date__lte=upto)
    return {row["account_id"]: (row["d"] or ZERO, row["c"] or ZERO)
            for row in qs.values("account_id").annotate(d=Sum("debit"), c=Sum("credit"))}


def account_balance(account, *, upto=None, party=None) -> Decimal:
    """Debit minus credit (positive = debit balance)."""
    qs = Entry.objects.filter(account=account)
    if upto:
        qs = qs.filter(voucher__date__lte=upto)
    if party is not None:
        qs = qs.filter(party=party)
    totals = _sum(qs)
    return totals["d"] - totals["c"]


def party_balance(party, *, upto=None) -> Decimal:
    """What the customer owes (positive) or has paid in advance (negative): debtors + advances."""
    qs = Entry.objects.filter(party=party, account__kind__in=[Account.Kind.DEBTORS, Account.Kind.ADVANCES])
    if upto:
        qs = qs.filter(voucher__date__lte=upto)
    totals = _sum(qs)
    return totals["d"] - totals["c"]


def unbalanced_vouchers():
    """Vouchers whose entries do not balance. Must always be empty."""
    money = DecimalField(max_digits=14, decimal_places=2)
    return (Voucher.objects
            .annotate(d=Coalesce(Sum("entries__debit"), Value(ZERO), output_field=money),
                      c=Coalesce(Sum("entries__credit"), Value(ZERO), output_field=money))
            .exclude(d=F("c")))
