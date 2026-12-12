"""Expense and other-income operations: the only code that posts them."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core import audit
from apps.core.models import AuditLog, CompanyProfile, NumberSeries
from apps.gst import engine
from apps.gst.engine import TaxError
from apps.gst.gstin import state_of
from apps.ledger import services as ledger
from apps.ledger.models import Account, FinancialYear, Voucher

from .models import Category, Expense

ZERO = Decimal("0.00")
K = Category.Kind
RANGES = {K.EXPENSE: (5100, 5999), K.INCOME: (4100, 4899)}

DEFAULT_CATEGORIES = [
    (K.EXPENSE, "Rent", "18"), (K.EXPENSE, "Electricity and water", "0"), (K.EXPENSE, "Salaries and wages", "0"),
    (K.EXPENSE, "Lab consumables and chemicals", "18"), (K.EXPENSE, "Repairs and maintenance", "18"),
    (K.EXPENSE, "Equipment calibration", "18"), (K.EXPENSE, "Courier and postage", "18"), (K.EXPENSE, "Travel and conveyance", "0"),
    (K.EXPENSE, "Internet and phone", "18"), (K.EXPENSE, "Office and stationery", "18"), (K.EXPENSE, "Professional fees", "18"),
    (K.EXPENSE, "Bank charges", "18"), (K.EXPENSE, "Software and subscriptions", "18"), (K.EXPENSE, "Miscellaneous expenses", "0"),
    (K.INCOME, "Interest received", "0"), (K.INCOME, "Discount received", "0"), (K.INCOME, "Refunds and reimbursements", "0"),
    (K.INCOME, "Grants and funding", "0"), (K.INCOME, "Miscellaneous income", "0"),
]


class ExpenseError(ValueError):
    pass


def _free_code(kind) -> str:
    low, high = RANGES[kind]
    used = set(Account.objects.filter(code__gte=str(low), code__lte=str(high)).values_list("code", flat=True))
    for code in range(low, high + 1):
        if str(code) not in used:
            return str(code)
    raise ExpenseError("No more account codes are free for this kind of category.")


@transaction.atomic
def create_category(kind, name, *, gst_rate=ZERO, hsn_sac="", user=None) -> Category:
    name = " ".join(name.split())[:80]
    if not name:
        raise ExpenseError("Give the category a name.")
    if Category.objects.filter(kind=kind, name__iexact=name).exists():
        raise ExpenseError(f"There is already a category called “{name}”.")
    group = Account.Group.EXPENSE if kind == K.EXPENSE else Account.Group.INCOME
    account = Account.objects.create(code=_free_code(kind), name=name, group=group, kind=Account.Kind.OTHER, created_by=user)
    return Category.objects.create(kind=kind, name=name, account=account, default_gst_rate=gst_rate, hsn_sac=hsn_sac[:12], created_by=user)


def ensure_default_categories():
    if Category.objects.exists():
        return
    for kind, name, rate in DEFAULT_CATEGORIES:
        create_category(kind, name, gst_rate=Decimal(rate))


def money_accounts():
    return Account.objects.filter(kind__in=[Account.Kind.CASH, Account.Kind.BANK], is_active=True, is_deleted=False).order_by("code")


def take_number(kind, day):
    fy = FinancialYear.for_date(day)
    prefix = "EX" if kind == K.EXPENSE else "OI"
    return f"{prefix}/{fy.code}/{NumberSeries.take(f'expenses:{kind}', fy.code):04d}", fy.code


def compute(*, amount, gst_rate, interstate, inclusive):
    try:
        return engine.compute([engine.LineIn(qty=1, rate=amount, gst_rate=gst_rate)], interstate=interstate, inclusive=inclusive,
                              tax_applicable=gst_rate > 0, round_to_rupee=False)
    except TaxError as error:
        raise ExpenseError(str(error)) from error


@transaction.atomic
def record(kind, *, category, date, amount, account, mode=Expense.Mode.CASH, gst_rate=ZERO, amount_includes_tax=False,
           supplier_gstin="", itc_eligible=True, party=None, payee_name="", description="", bill_no="", reference="",
           notes="", attachment=None, user=None) -> Expense:
    amount = engine.money(amount or 0)
    if amount <= 0:
        raise ExpenseError("Enter an amount more than zero.")
    if category.kind != kind or not category.is_active:
        raise ExpenseError("Choose a category of the right kind.")
    if account.kind not in (Account.Kind.CASH, Account.Kind.BANK):
        raise ExpenseError("Choose a cash or bank account.")
    if mode == Expense.Mode.CASH and account.kind != Account.Kind.CASH:
        raise ExpenseError("Cash goes through a cash account.")
    company = CompanyProfile.get()
    supplier_gstin = supplier_gstin.strip().upper()
    gst_rate = Decimal(gst_rate or 0)
    if kind == K.INCOME:
        # Taxable sales belong on a tax invoice; other income here carries no GST.
        gst_rate, supplier_gstin, itc_eligible = ZERO, "", False
    elif party is not None and not supplier_gstin and party.gst_registered:
        supplier_gstin = party.gst_number
    if gst_rate and not supplier_gstin:
        raise ExpenseError("GST can only be entered with the supplier's GSTIN. Without it, enter the full amount with GST 0%.")
    supplier_state = state_of(supplier_gstin) or (party.state_code if party else "") or company.state_code
    interstate = supplier_state != company.state_code
    result = compute(amount=amount, gst_rate=gst_rate, interstate=interstate, inclusive=amount_includes_tax)
    try:
        ledger.ensure_open(date)
    except ledger.PeriodLocked as error:
        raise ExpenseError(str(error)) from error
    number, fy_code = take_number(kind, date)
    entry = Expense.objects.create(
        kind=kind, number=number, fy_code=fy_code, date=date, category=category, party=party,
        payee_name=(payee_name or (party.party_name if party else ""))[:180], description=description[:300], bill_no=bill_no[:40],
        supplier_gstin=supplier_gstin, supplier_state=supplier_state, is_interstate=interstate, gst_rate=gst_rate,
        amount_includes_tax=amount_includes_tax, itc_eligible=itc_eligible and gst_rate > 0, taxable=result.taxable,
        cgst=result.cgst, sgst=result.sgst, igst=result.igst, round_off=ZERO, total=result.total, mode=mode, account=account,
        reference=reference[:60], notes=notes, attachment=attachment, created_by=user, updated_by=user,
    )
    acc = ledger.system_account
    if kind == K.EXPENSE:
        cost = entry.taxable if entry.itc_eligible else entry.total
        lines = [ledger.Line(category.account, debit=cost)]
        if entry.itc_eligible:
            lines += [ledger.Line(acc(Account.Kind.INPUT_CGST), debit=entry.cgst), ledger.Line(acc(Account.Kind.INPUT_SGST), debit=entry.sgst),
                      ledger.Line(acc(Account.Kind.INPUT_IGST), debit=entry.igst)]
        lines.append(ledger.Line(account, credit=entry.total))
        vtype = Voucher.Type.EXPENSE
    else:
        lines = [ledger.Line(account, debit=entry.total), ledger.Line(category.account, credit=entry.total)]
        vtype = Voucher.Type.OTHER_INCOME
    try:
        entry.voucher = ledger.post(vtype, date, lines, reference=number, source=entry, user=user,
                                    narration=f"{category.name}: {entry.payee_name or entry.description}"[:255])
    except ledger.LedgerError as error:
        raise ExpenseError(str(error)) from error
    entry.save(update_fields=["voucher", "updated_at"])
    return entry


@transaction.atomic
def cancel(entry: Expense, reason: str, user) -> Expense:
    entry = Expense.objects.select_for_update().get(pk=entry.pk)
    if entry.status == Expense.Status.CANCELLED:
        raise ExpenseError("Already cancelled.")
    if not reason.strip():
        raise ExpenseError("Give a reason for cancelling.")
    try:
        ledger.reverse(entry.voucher, timezone.localdate(), user=user, narration=f"Cancelled {entry.number}: {reason}")
    except ledger.PeriodLocked as error:
        raise ExpenseError(str(error)) from error
    entry.status, entry.cancelled_at, entry.cancel_reason, entry.updated_by = Expense.Status.CANCELLED, timezone.now(), reason[:200], user
    entry.save()
    audit.record(AuditLog.Action.STATUS, entry, changes={"status": ["posted", "cancelled"], "reason": reason[:200]})
    return entry


def by_category(kind, start, end):
    """[(category name, total)] for posted entries in the period, largest first."""
    rows = (Expense.objects.filter(kind=kind, status=Expense.Status.POSTED, date__range=(start, end))
            .values("category__name").annotate(total=Sum("total")).order_by("-total"))
    return [(r["category__name"], r["total"]) for r in rows]


def itc_summary(start, end) -> dict:
    rows = Expense.objects.filter(kind=K.EXPENSE, status=Expense.Status.POSTED, itc_eligible=True, date__range=(start, end))
    totals = rows.aggregate(cgst=Sum("cgst"), sgst=Sum("sgst"), igst=Sum("igst"))
    return {k: v or ZERO for k, v in totals.items()}
