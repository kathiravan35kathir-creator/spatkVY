"""Cash and bank operations: the only code that posts transfers and opening balances, and clears cheques."""
import datetime
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import DecimalField, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.core import audit
from apps.core.models import AuditLog, NumberSeries
from apps.gst import engine
from apps.ledger import services as ledger
from apps.ledger.models import Account, Entry, FinancialYear, Voucher

from .models import ChequeStatus, OpeningBalance, Transfer

ZERO = Decimal("0.00")
MONEY_KINDS = [Account.Kind.CASH, Account.Kind.BANK]


class CashBankError(ValueError):
    pass


def money_accounts(include_inactive=False):
    qs = Account.objects.filter(kind__in=MONEY_KINDS, is_deleted=False)
    if not include_inactive:
        qs = qs.filter(is_active=True)
    return qs.order_by("kind", "code")


def balances():
    """[(account, balance)] for every active cash and bank account."""
    return [(a, ledger.account_balance(a)) for a in money_accounts()]


@transaction.atomic
def add_account(kind, name, *, bank_name="", account_number="", ifsc="", user=None) -> Account:
    name = " ".join(name.split())[:120]
    if not name:
        raise CashBankError("Give the account a name.")
    if kind not in MONEY_KINDS:
        raise CashBankError("Choose cash or bank.")
    low, high = (1001, 1009) if kind == Account.Kind.CASH else (1011, 1099)
    used = set(Account.objects.filter(code__gte=str(low), code__lte=str(high)).values_list("code", flat=True))
    code = next((str(c) for c in range(low, high + 1) if str(c) not in used), None)
    if code is None:
        raise CashBankError("No more account codes are free for this kind of account.")
    return Account.objects.create(code=code, name=name, group=Account.Group.ASSET, kind=kind, bank_name=bank_name[:120],
                                  account_number=account_number[:30], ifsc=ifsc.upper()[:11], created_by=user)


# --------------------------------------------------------------------------- transfers

@transaction.atomic
def transfer(*, date, from_account, to_account, amount, reference="", notes="", user=None) -> Transfer:
    amount = engine.money(amount or 0)
    if amount <= 0:
        raise CashBankError("Enter an amount more than zero.")
    if from_account.pk == to_account.pk:
        raise CashBankError("Choose two different accounts.")
    if from_account.kind not in MONEY_KINDS or to_account.kind not in MONEY_KINDS:
        raise CashBankError("Transfers are only between cash and bank accounts.")
    try:
        ledger.ensure_open(date)
    except ledger.PeriodLocked as error:
        raise CashBankError(str(error)) from error
    fy = FinancialYear.for_date(date)
    number = f"TR/{fy.code}/{NumberSeries.take('cash_bank:transfer', fy.code):04d}"
    item = Transfer.objects.create(number=number, fy_code=fy.code, date=date, from_account=from_account, to_account=to_account,
                                   amount=amount, reference=reference[:60], notes=notes[:300], created_by=user, updated_by=user)
    item.voucher = ledger.post(Voucher.Type.CONTRA, date, [ledger.Line(to_account, debit=amount), ledger.Line(from_account, credit=amount)],
                               reference=number, source=item, user=user,
                               narration=f"{item.kind_label}: {from_account.name} → {to_account.name}")
    item.save(update_fields=["voucher", "updated_at"])
    return item


@transaction.atomic
def cancel_transfer(item: Transfer, reason: str, user) -> Transfer:
    item = Transfer.objects.select_for_update().get(pk=item.pk)
    if item.status == Transfer.Status.CANCELLED:
        raise CashBankError("Already cancelled.")
    if not reason.strip():
        raise CashBankError("Give a reason for cancelling.")
    try:
        ledger.reverse(item.voucher, timezone.localdate(), user=user, narration=f"Cancelled {item.number}: {reason}")
    except ledger.PeriodLocked as error:
        raise CashBankError(str(error)) from error
    item.status, item.cancelled_at, item.cancel_reason, item.updated_by = Transfer.Status.CANCELLED, timezone.now(), reason[:200], user
    item.save()
    audit.record(AuditLog.Action.STATUS, item, changes={"status": ["posted", "cancelled"], "reason": reason[:200]})
    return item


# --------------------------------------------------------------------------- opening balances

def current_opening(*, account=None, party=None):
    return OpeningBalance.objects.filter(is_current=True, account=account, party=party).first()


def _opening_lines(target_account, party, side, amount):
    equity = ledger.system_account(Account.Kind.OPENING)
    signed = amount if side == OpeningBalance.Side.DEBIT else -amount
    return [ledger.Line(target_account, debit=signed, party=party), ledger.Line(equity, credit=signed)]


@transaction.atomic
def set_opening(*, date, amount, side=OpeningBalance.Side.DEBIT, account=None, party=None, user=None):
    """Post (or replace) one opening balance. A zero amount just removes the old one. Returns the new row or None."""
    if (account is None) == (party is None):
        raise CashBankError("Choose either an account or a party.")
    amount = engine.money(amount or 0)
    if amount < 0:
        raise CashBankError("Enter the amount without a minus sign and choose the side.")
    if account is not None and account.kind not in MONEY_KINDS:
        raise CashBankError("Opening balances here are for cash and bank accounts.")
    if party is not None:
        target = ledger.system_account(Account.Kind.DEBTORS if side == OpeningBalance.Side.DEBIT else Account.Kind.CREDITORS)
    else:
        target = account
    try:
        ledger.ensure_open(date)
    except ledger.PeriodLocked as error:
        raise CashBankError(str(error)) from error
    old = OpeningBalance.objects.select_for_update().filter(is_current=True, account=account, party=party).first()
    if old is not None:
        try:
            ledger.reverse(old.voucher, date if date >= old.date else old.date, user=user, narration="Opening balance replaced")
        except ledger.PeriodLocked as error:
            raise CashBankError(str(error)) from error
        old.is_current, old.updated_by = False, user
        old.save(update_fields=["is_current", "updated_by", "updated_at"])
    if amount == 0:
        return None
    row = OpeningBalance.objects.create(account=account, party=party, side=side, amount=amount, date=date, created_by=user, updated_by=user)
    name = account.name if account is not None else party.party_name
    row.voucher = ledger.post(Voucher.Type.OPENING, date, _opening_lines(target, party, side, amount), reference="Opening",
                              source=row, user=user, narration=f"Opening balance: {name}")
    row.save(update_fields=["voucher", "updated_at"])
    audit.record(AuditLog.Action.CREATE, row, changes={"opening": str(amount), "side": side, "for": name})
    return row


def suggested_party_openings():
    """Parties whose profile has an opening balance, with what is posted now (if anything)."""
    from apps.parties.models import Party
    rows = []
    for party in Party.objects.filter(is_deleted=False).exclude(opening_balance=0).order_by("party_name"):
        side = OpeningBalance.Side.DEBIT if party.balance_type == Party.BalanceType.RECEIVE else OpeningBalance.Side.CREDIT
        rows.append({"party": party, "side": side, "amount": party.opening_balance, "posted": current_opening(party=party)})
    return rows


# --------------------------------------------------------------------------- statements

def statement(account, start, end):
    money = DecimalField(max_digits=14, decimal_places=2)
    before = Entry.objects.filter(account=account, voucher__date__lt=start).aggregate(
        d=Coalesce(Sum("debit"), Value(ZERO), output_field=money), c=Coalesce(Sum("credit"), Value(ZERO), output_field=money))
    opening = before["d"] - before["c"]
    running, rows, money_in, money_out = opening, [], ZERO, ZERO
    entries = (Entry.objects.filter(account=account, voucher__date__range=(start, end))
               .select_related("voucher", "party").order_by("voucher__date", "voucher__created_at", "position"))
    for e in entries:
        running += e.debit - e.credit
        money_in += e.debit
        money_out += e.credit
        rows.append({"entry": e, "balance": running})
    return {"opening": opening, "rows": rows, "money_in": money_in, "money_out": money_out, "closing": running}


# --------------------------------------------------------------------------- cheques

@dataclass
class Cheque:
    source: str
    obj: object
    number: str
    date: object
    amount: Decimal
    party: str
    account: object
    status: str
    cleared_on: object
    url: str

    @property
    def key(self):
        return f"{self.source}:{self.obj.pk}"


def cheques(*, status=""):
    from apps.billing.models import Payment
    from apps.expenses.models import Expense
    from apps.purchases.models import SupplierPayment
    found = {(c.source, str(c.source_id)): c for c in ChequeStatus.objects.all()}
    items = []

    def add(source, obj, number, date, amount, party, cancelled):
        saved = found.get((source, str(obj.pk)))
        state = saved.status if saved else ChequeStatus.Status.PENDING
        if cancelled and state != ChequeStatus.Status.BOUNCED:
            state = "cancelled"
        items.append(Cheque(source, obj, number or "—", date, amount, party, obj.account, state, saved.cleared_on if saved else None,
                            obj.get_absolute_url()))

    for p in Payment.objects.filter(mode=Payment.Mode.CHEQUE).select_related("customer", "account"):
        add(ChequeStatus.Source.RECEIPT, p, p.cheque_no, p.cheque_date or p.date, p.amount, p.customer.party_name, p.status == Payment.Status.CANCELLED)
    for p in SupplierPayment.objects.filter(mode=SupplierPayment.Mode.CHEQUE).select_related("supplier", "account"):
        add(ChequeStatus.Source.PAYMENT, p, p.cheque_no, p.cheque_date or p.date, p.amount, p.supplier.party_name, p.status == SupplierPayment.Status.CANCELLED)
    for e in Expense.objects.filter(mode=Expense.Mode.CHEQUE).select_related("account"):
        add(ChequeStatus.Source.EXPENSE, e, e.reference, e.date, e.total, e.payee_name, e.status == Expense.Status.CANCELLED)
    if status:
        items = [c for c in items if c.status == status]
    return sorted(items, key=lambda c: (c.status != "pending", c.date), reverse=False)


def _source_object(source, pk):
    from apps.billing.models import Payment
    from apps.expenses.models import Expense
    from apps.purchases.models import SupplierPayment
    model = {ChequeStatus.Source.RECEIPT: Payment, ChequeStatus.Source.PAYMENT: SupplierPayment, ChequeStatus.Source.EXPENSE: Expense}.get(source)
    if model is None:
        raise CashBankError("Unknown cheque.")
    obj = model.objects.filter(pk=pk, mode="cheque").first()
    if obj is None:
        raise CashBankError("Cheque not found.")
    return obj


@transaction.atomic
def mark_cheque(source, pk, status, *, user, cleared_on=None, note=""):
    """Cleared: just records the date. Bounced: cancels the receipt / payment / expense, which reverses its entries."""
    obj = _source_object(source, pk)
    if getattr(obj, "status", "") == "cancelled":
        raise CashBankError("This entry is already cancelled.")
    row, _ = ChequeStatus.objects.get_or_create(source=source, source_id=obj.pk, defaults={"created_by": user})
    if row.status == ChequeStatus.Status.BOUNCED:
        raise CashBankError("This cheque is already marked bounced.")
    if status == ChequeStatus.Status.CLEARED:
        row.status, row.cleared_on = status, cleared_on or timezone.localdate()
    elif status == ChequeStatus.Status.BOUNCED:
        reason = f"Cheque bounced{': ' + note if note else ''}"
        perms = {ChequeStatus.Source.RECEIPT: "billing.change_payment", ChequeStatus.Source.PAYMENT: "purchases.change_supplierpayment",
                 ChequeStatus.Source.EXPENSE: "expenses.cancel_expense"}
        if user is not None and not user.has_perm(perms[source]):
            raise CashBankError("You are not allowed to cancel this entry.")
        try:
            if source == ChequeStatus.Source.RECEIPT:
                from apps.billing import services as billing
                billing.cancel_payment(obj, reason, user)
            elif source == ChequeStatus.Source.PAYMENT:
                from apps.purchases import services as purchases
                purchases.cancel_payment(obj, reason, user)
            else:
                from apps.expenses import services as expenses
                expenses.cancel(obj, reason, user)
        except ValueError as error:
            raise CashBankError(str(error)) from error
        row.status, row.cleared_on = status, None
    elif status == ChequeStatus.Status.PENDING:
        row.status, row.cleared_on = status, None
    else:
        raise CashBankError("Unknown status.")
    row.note, row.updated_by = note[:200], user
    row.save()
    audit.record(AuditLog.Action.STATUS, row, changes={"cheque": status, "source": source})
    return row


def recent_movements(limit=12):
    return (Entry.objects.filter(account__kind__in=MONEY_KINDS).select_related("voucher", "account", "party")
            .order_by("-voucher__date", "-voucher__created_at")[:limit])


def default_period():
    today = timezone.localdate()
    return today - datetime.timedelta(days=30), today
