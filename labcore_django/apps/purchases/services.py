"""Purchase operations. Views call these; nothing else changes purchase amounts or posts them.

Life cycle:  draft ──post──▶ posted (unpaid) ──(Payment-Out)──▶ partly_paid ──▶ paid
               │               │
               └─discard       └─cancel──▶ cancelled (number kept, ledger reversed)

Returns (debit notes) refer to a posted bill of the same supplier and lower what we owe on it.
"""
import datetime
from dataclasses import dataclass
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core import audit
from apps.core.models import AuditLog, CompanyProfile, NumberSeries
from apps.gst import engine
from apps.gst.engine import TaxError
from apps.ledger import services as ledger
from apps.ledger.models import Account, FinancialYear, Voucher

from .models import Bill, BillLine, SupplierAllocation, SupplierPayment

ZERO = Decimal("0.00")
T, S = Bill.Type, Bill.Status


class PurchaseError(ValueError):
    pass


@dataclass
class LineData:
    description: str
    qty: Decimal
    rate: Decimal
    gst_rate: Decimal
    item: object = None
    sac_hsn: str = ""
    unit: str = "nos"
    discount_pct: Decimal = ZERO
    discount_amount: Decimal = ZERO


def take_number(kind: str, day) -> tuple[str, str]:
    fy = FinancialYear.for_date(day)
    prefix = {"bill": "PB", "return": "DN", "payment": "PY"}[kind]
    serial = NumberSeries.take(f"purchases:{kind}", fy.code)
    return f"{prefix}/{fy.code}/{serial:04d}", fy.code


def _address(party) -> str:
    parts = [party.billing_address_line_1, party.billing_address_line_2, party.billing_city, party.billing_state, party.billing_pincode]
    return ", ".join(p for p in parts if p)


def snapshot_supplier(bill: Bill, supplier):
    company = CompanyProfile.get()
    bill.supplier = supplier
    bill.party_name = supplier.company_name or supplier.party_name
    bill.party_gstin = supplier.gst_number if supplier.gst_registered else ""
    bill.party_address = _address(supplier)
    bill.party_state = supplier.state_code or company.state_code
    bill.company_state = company.state_code
    bill.is_interstate = engine.is_interstate(bill.party_state, bill.company_state)
    # An unregistered supplier cannot charge GST, unless we pay it ourselves under reverse charge.
    bill.tax_applicable = bool(bill.party_gstin) or bill.reverse_charge
    if not bill.tax_applicable:
        bill.itc_eligible = False


def _require_draft(bill):
    if not bill.is_draft:
        raise PurchaseError("Only drafts can be changed. Cancel it, or record a purchase return.")


@transaction.atomic
def create_draft(supplier, *, user, doc_type=T.BILL, date=None, lines=(), bill_discount=ZERO, supplier_invoice_no="",
                 due_date=None, notes="", price_includes_tax=False, reverse_charge=False, itc_eligible=True,
                 original_bill=None, reason="") -> Bill:
    bill = Bill(doc_type=doc_type, date=date or timezone.localdate(), created_by=user, updated_by=user,
                supplier_invoice_no=supplier_invoice_no.strip()[:40], notes=notes, price_includes_tax=price_includes_tax,
                reverse_charge=reverse_charge, itc_eligible=itc_eligible, original_bill=original_bill, reason=reason[:200])
    snapshot_supplier(bill, supplier)
    if original_bill is not None:  # a return keeps the bill's tax position
        for field in ("party_name", "party_gstin", "party_address", "party_state", "company_state", "is_interstate",
                      "tax_applicable", "reverse_charge", "itc_eligible", "price_includes_tax"):
            setattr(bill, field, getattr(original_bill, field))
    if doc_type == T.BILL:
        bill.due_date = due_date or bill.date + datetime.timedelta(days=supplier.credit_days or 30)
    bill.save()
    set_lines(bill, lines, bill_discount=bill_discount, user=user)
    return bill


@transaction.atomic
def set_lines(bill: Bill, lines, *, bill_discount=ZERO, user=None):
    _require_draft(bill)
    bill.lines.all().delete()
    for position, data in enumerate(lines):
        item = data.item
        BillLine.objects.create(
            bill=bill, position=position, item=item, description=data.description[:300],
            sac_hsn=(data.sac_hsn or (item.hsn_sac if item else ""))[:12], qty=data.qty, unit=(data.unit or "nos")[:12],
            rate=data.rate, gst_rate=data.gst_rate, discount_pct=data.discount_pct or ZERO,
            discount_amount=data.discount_amount or ZERO, created_by=user,
        )
    bill.bill_discount = engine.money(bill_discount or ZERO)
    recalculate(bill, user=user)
    return bill


def recalculate(bill: Bill, *, user=None):
    lines = list(bill.lines.all())
    try:
        result = engine.compute(
            [engine.LineIn(qty=l.qty, rate=l.rate, gst_rate=l.gst_rate, discount_pct=l.discount_pct, discount_amount=l.discount_amount)
             for l in lines],
            interstate=bill.is_interstate, inclusive=bill.price_includes_tax, bill_discount=bill.bill_discount,
            tax_applicable=bill.tax_applicable,
        )
    except TaxError as error:
        raise PurchaseError(str(error)) from error
    for line, out in zip(lines, result.lines):
        line.taxable, line.cgst, line.sgst, line.igst, line.total = out.taxable, out.cgst, out.sgst, out.igst, out.total
        if not bill.tax_applicable:
            line.gst_rate = ZERO
        line.save(update_fields=["taxable", "cgst", "sgst", "igst", "total", "gst_rate", "updated_at"])
    for field in ("subtotal", "line_discount", "bill_discount", "taxable", "cgst", "sgst", "igst"):
        setattr(bill, field, getattr(result, field))
    if bill.reverse_charge:
        # The supplier is paid only the value; the tax is ours to pay to the government.
        payable = result.taxable
        bill.total = payable.quantize(engine.RUPEE)
        bill.round_off = bill.total - payable
    else:
        bill.round_off, bill.total = result.round_off, result.total
    bill.balance_due = bill.total if bill.doc_type == T.BILL else ZERO
    bill.updated_by = user or bill.updated_by
    bill.save()
    return result


def discard_draft(bill: Bill, user):
    _require_draft(bill)
    audit.record(AuditLog.Action.DELETE, bill, changes={"draft": bill.get_doc_type_display(), "total": bill.total})
    bill.lines.all().delete()
    bill.delete()


# --------------------------------------------------------------------------- post

def _ledger_lines(bill: Bill):
    acc = ledger.system_account
    sign = -1 if bill.doc_type == T.RETURN else 1
    taxes = [(Account.Kind.INPUT_CGST, Account.Kind.CGST, bill.cgst), (Account.Kind.INPUT_SGST, Account.Kind.SGST, bill.sgst),
             (Account.Kind.INPUT_IGST, Account.Kind.IGST, bill.igst)]
    purchases_value = bill.taxable
    lines = []
    for input_kind, _output_kind, amount in taxes:
        if not amount:
            continue
        if bill.itc_eligible:
            lines.append(ledger.Line(acc(input_kind), debit=sign * amount))
        else:
            purchases_value += amount  # no credit: the tax is part of the cost
        if bill.reverse_charge:
            lines.append(ledger.Line(acc(Account.Kind.RCM_PAYABLE), credit=sign * amount))
    lines.insert(0, ledger.Line(acc(Account.Kind.PURCHASES), debit=sign * purchases_value))
    lines.append(ledger.Line(acc(Account.Kind.ROUND_OFF), debit=sign * bill.round_off))
    lines.append(ledger.Line(acc(Account.Kind.CREDITORS), credit=sign * bill.total, party=bill.supplier))
    return lines


@transaction.atomic
def post(bill: Bill, user) -> Bill:
    bill = Bill.objects.select_for_update().get(pk=bill.pk)
    _require_draft(bill)
    if not bill.lines.exists():
        raise PurchaseError("Add at least one line before posting.")
    if bill.total <= 0:
        raise PurchaseError("The total must be more than zero.")
    if bill.doc_type == T.BILL and not bill.supplier_invoice_no:
        raise PurchaseError("Enter the supplier's bill number. It is needed for GST and to catch duplicates.")
    try:
        ledger.ensure_open(bill.date)
    except ledger.PeriodLocked as error:
        raise PurchaseError(str(error)) from error
    if bill.doc_type == T.RETURN:
        _check_return(bill)
    bill.number, bill.fy_code = take_number(bill.doc_type, bill.date)
    bill.status, bill.posted_at, bill.updated_by = S.POSTED, timezone.now(), user
    if bill.doc_type == T.BILL:
        bill.balance_due = bill.total
    try:
        with transaction.atomic():
            bill.save()
    except IntegrityError:
        raise PurchaseError(f"Bill no. {bill.supplier_invoice_no} from {bill.party_name} is already entered.")
    vtype = Voucher.Type.DEBIT_NOTE if bill.doc_type == T.RETURN else Voucher.Type.PURCHASE
    try:
        bill.voucher = ledger.post(vtype, bill.date, _ledger_lines(bill), reference=bill.number, source=bill, user=user,
                                   narration=f"{bill.get_doc_type_display()} {bill.number} ({bill.supplier_invoice_no}) from {bill.party_name}")
    except ledger.LedgerError as error:
        raise PurchaseError(str(error)) from error
    bill.save(update_fields=["voucher", "updated_at"])
    if bill.doc_type == T.RETURN:
        original = Bill.objects.select_for_update().get(pk=bill.original_bill_id)
        original.amount_returned += bill.total
        refresh_status(original)
    from apps.stock import services as stock
    stock.on_bill_posted(bill, user)
    audit.record(AuditLog.Action.STATUS, bill, changes={"status": ["draft", "posted"], "number": bill.number, "total": bill.total})
    return bill


def _check_return(bill):
    original = bill.original_bill
    if original is None or original.doc_type != T.BILL or original.status in (S.DRAFT, S.CANCELLED):
        raise PurchaseError("A purchase return must refer to a posted, not cancelled, purchase bill.")
    if original.supplier_id != bill.supplier_id:
        raise PurchaseError("The return and the bill must be for the same supplier.")
    room = original.total - original.amount_returned
    if bill.total > room:
        raise PurchaseError(f"This return (₹{bill.total}) is more than what is left on {original.number} (₹{room}).")


def refresh_status(bill: Bill):
    if bill.doc_type != T.BILL or bill.status in (S.DRAFT, S.CANCELLED):
        bill.save()
        return bill
    paid = bill.allocations.filter(payment__status=SupplierPayment.Status.POSTED).aggregate(s=Sum("amount"))["s"] or ZERO
    bill.amount_paid = paid
    bill.balance_due = max(bill.total - paid - bill.amount_returned, ZERO)
    if bill.balance_due == 0:
        bill.status = S.PAID
    elif paid + bill.amount_returned > 0:
        bill.status = S.PARTLY_PAID
    else:
        bill.status = S.POSTED
    bill.save()
    return bill


def return_for(bill: Bill, *, user, reason="Goods returned") -> Bill:
    if bill.doc_type != T.BILL or bill.status in (S.DRAFT, S.CANCELLED):
        raise PurchaseError("Returns can only be recorded against a posted purchase bill.")
    lines = [LineData(l.description, l.qty, l.rate, l.gst_rate, l.item, l.sac_hsn, l.unit, l.discount_pct, l.discount_amount)
             for l in bill.lines.select_related("item")]
    return create_draft(bill.supplier, user=user, doc_type=T.RETURN, lines=lines, original_bill=bill, reason=reason,
                        supplier_invoice_no="", notes=f"Against {bill.number} (supplier bill {bill.supplier_invoice_no})")


@transaction.atomic
def cancel(bill: Bill, reason: str, user) -> Bill:
    bill = Bill.objects.select_for_update().get(pk=bill.pk)
    if bill.is_draft:
        raise PurchaseError("Drafts are discarded, not cancelled.")
    if bill.status == S.CANCELLED:
        raise PurchaseError("Already cancelled.")
    if not reason.strip():
        raise PurchaseError("Give a reason for cancelling.")
    if bill.doc_type == T.BILL:
        if bill.allocations.filter(payment__status=SupplierPayment.Status.POSTED).exists():
            raise PurchaseError("Cancel the payments made against this bill first.")
        if bill.returns.exclude(status__in=[S.DRAFT, S.CANCELLED]).exists():
            raise PurchaseError("Cancel the returns recorded against this bill first.")
    old = bill.status
    if bill.voucher_id:
        try:
            ledger.reverse(bill.voucher, timezone.localdate(), user=user, narration=f"Cancelled {bill.number}: {reason}")
        except ledger.PeriodLocked as error:
            raise PurchaseError(str(error)) from error
    bill.status, bill.cancelled_at, bill.cancel_reason, bill.balance_due, bill.updated_by = S.CANCELLED, timezone.now(), reason[:200], ZERO, user
    bill.save()
    if bill.doc_type == T.RETURN and bill.original_bill_id:
        original = Bill.objects.select_for_update().get(pk=bill.original_bill_id)
        original.amount_returned -= bill.total
        refresh_status(original)
    from apps.stock import services as stock
    stock.on_bill_cancelled(bill, user)
    audit.record(AuditLog.Action.STATUS, bill, changes={"status": [old, "cancelled"], "reason": reason[:200]})
    return bill


# --------------------------------------------------------------------------- Payment-Out

def money_accounts():
    return Account.objects.filter(kind__in=[Account.Kind.CASH, Account.Kind.BANK], is_active=True, is_deleted=False).order_by("code")


def open_bills(supplier):
    return Bill.objects.filter(supplier=supplier, doc_type=T.BILL, status__in=[S.POSTED, S.PARTLY_PAID]).order_by("due_date", "date")


def supplier_advance(supplier) -> Decimal:
    return sum((p.unallocated for p in SupplierPayment.objects.filter(supplier=supplier, status=SupplierPayment.Status.POSTED)
                .prefetch_related("allocations")), ZERO)


@transaction.atomic
def record_payment(supplier, *, date, mode, account, amount, tds_amount=ZERO, reference="", allocations=(), user=None,
                   cheque_no="", cheque_date=None, notes="") -> SupplierPayment:
    amount, tds_amount = engine.money(amount or 0), engine.money(tds_amount or 0)
    if amount < 0 or tds_amount < 0 or amount + tds_amount <= 0:
        raise PurchaseError("Enter the amount paid (and any TDS deducted).")
    if account.kind not in (Account.Kind.CASH, Account.Kind.BANK):
        raise PurchaseError("Choose a cash or bank account.")
    clean, allocated = [], ZERO
    for bill, value in allocations:
        value = engine.money(value or 0)
        if value <= 0:
            continue
        bill = Bill.objects.select_for_update().get(pk=bill.pk)
        if bill.supplier_id != supplier.pk or not bill.is_open:
            raise PurchaseError(f"{bill} is not an open bill of this supplier.")
        if value > bill.balance_due:
            raise PurchaseError(f"₹{value} is more than the balance on {bill.number} (₹{bill.balance_due}).")
        clean.append((bill, value))
        allocated += value
    if allocated > amount + tds_amount:
        raise PurchaseError("You have allocated more than was paid plus TDS.")
    number, fy_code = take_number("payment", date)
    payment = SupplierPayment.objects.create(
        supplier=supplier, number=number, fy_code=fy_code, date=date, mode=mode, account=account, amount=amount,
        tds_amount=tds_amount, reference=reference[:60], cheque_no=cheque_no[:20], cheque_date=cheque_date, notes=notes,
        created_by=user, updated_by=user,
    )
    acc = ledger.system_account
    try:
        payment.voucher = ledger.post(Voucher.Type.PAYMENT, date, [
            ledger.Line(acc(Account.Kind.CREDITORS), debit=allocated, party=supplier),
            ledger.Line(acc(Account.Kind.SUPPLIER_ADVANCES), debit=amount + tds_amount - allocated, party=supplier),
            ledger.Line(account, credit=amount),
            ledger.Line(acc(Account.Kind.TDS_PAYABLE), credit=tds_amount, party=supplier),
        ], reference=number, source=payment, user=user, narration=f"Payment {number} to {supplier.party_name} ({payment.get_mode_display()})")
    except ledger.LedgerError as error:
        raise PurchaseError(str(error)) from error
    payment.save(update_fields=["voucher", "updated_at"])
    for bill, value in clean:
        SupplierAllocation.objects.create(payment=payment, bill=bill, amount=value, date=date, created_by=user)
        refresh_status(bill)
    return payment


@transaction.atomic
def apply_advance(payment: SupplierPayment, bill: Bill, amount, user, date=None) -> SupplierAllocation:
    payment = SupplierPayment.objects.select_for_update().get(pk=payment.pk)
    bill = Bill.objects.select_for_update().get(pk=bill.pk)
    amount, date = engine.money(amount), date or timezone.localdate()
    if payment.status != SupplierPayment.Status.POSTED or payment.supplier_id != bill.supplier_id:
        raise PurchaseError("Use a posted payment to the same supplier.")
    if not bill.is_open:
        raise PurchaseError("Choose an open bill.")
    if amount <= 0 or amount > payment.unallocated or amount > bill.balance_due:
        raise PurchaseError(f"Enter up to ₹{min(payment.unallocated, bill.balance_due)}.")
    acc = ledger.system_account
    try:
        voucher = ledger.post(Voucher.Type.ADJUSTMENT, date, [
            ledger.Line(acc(Account.Kind.CREDITORS), debit=amount, party=payment.supplier),
            ledger.Line(acc(Account.Kind.SUPPLIER_ADVANCES), credit=amount, party=payment.supplier),
        ], reference=bill.number, source=payment, user=user, narration=f"Advance {payment.number} applied to {bill.number}")
    except ledger.LedgerError as error:
        raise PurchaseError(str(error)) from error
    allocation = SupplierAllocation.objects.create(payment=payment, bill=bill, amount=amount, date=date, voucher=voucher, created_by=user)
    refresh_status(bill)
    return allocation


@transaction.atomic
def cancel_payment(payment: SupplierPayment, reason: str, user) -> SupplierPayment:
    payment = SupplierPayment.objects.select_for_update().get(pk=payment.pk)
    if payment.status == SupplierPayment.Status.CANCELLED:
        raise PurchaseError("Already cancelled.")
    if not reason.strip():
        raise PurchaseError("Give a reason for cancelling.")
    today = timezone.localdate()
    try:
        for allocation in payment.allocations.exclude(voucher=None).select_related("voucher"):
            ledger.reverse(allocation.voucher, today, user=user, narration=f"Payment {payment.number} cancelled")
        ledger.reverse(payment.voucher, today, user=user, narration=f"Payment {payment.number} cancelled: {reason}")
    except ledger.PeriodLocked as error:
        raise PurchaseError(str(error)) from error
    payment.status, payment.cancelled_at, payment.cancel_reason, payment.updated_by = (
        SupplierPayment.Status.CANCELLED, timezone.now(), reason[:200], user)
    payment.save()
    for bill in Bill.objects.filter(allocations__payment=payment).distinct():
        refresh_status(bill)
    audit.record(AuditLog.Action.STATUS, payment, changes={"status": ["posted", "cancelled"], "reason": reason[:200]})
    return payment


def supplier_balance(supplier, *, upto=None) -> Decimal:
    """What we owe the supplier (positive) or have paid in advance (negative)."""
    owed = -ledger.account_balance(ledger.system_account(Account.Kind.CREDITORS), upto=upto, party=supplier)
    advance = ledger.account_balance(ledger.system_account(Account.Kind.SUPPLIER_ADVANCES), upto=upto, party=supplier)
    return owed - advance


def itc_summary(start, end) -> dict:
    """Input tax credit from posted bills less returns, plus expenses with GST, for GSTR-3B table 4."""
    from apps.expenses.services import itc_summary as expense_itc
    rows = Bill.objects.filter(date__range=(start, end), itc_eligible=True).exclude(status__in=[S.DRAFT, S.CANCELLED])
    out = {"cgst": ZERO, "sgst": ZERO, "igst": ZERO, "rcm_cgst": ZERO, "rcm_sgst": ZERO, "rcm_igst": ZERO}
    for bill in rows:
        sign = -1 if bill.doc_type == T.RETURN else 1
        prefix = "rcm_" if bill.reverse_charge else ""
        out[prefix + "cgst"] += sign * bill.cgst
        out[prefix + "sgst"] += sign * bill.sgst
        out[prefix + "igst"] += sign * bill.igst
    for key, value in expense_itc(start, end).items():
        out[key] += value
    out["total"] = sum(out.values(), ZERO)
    return out
