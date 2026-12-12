"""SparkVy Billing operations. Views call these; nothing else changes billing amounts or posts.

Life cycle:  draft ──issue──▶ issued ──(receipts)──▶ partly_paid ──▶ paid
                │                │
                │                ├─cancel──▶ cancelled (number kept, ledger reversed)
                └─discard        └─convert (quotation/proforma)──▶ converted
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

from .models import Allocation, Document, Line, Payment

ZERO = Decimal("0.00")
T, S = Document.Type, Document.Status


class BillingError(ValueError):
    pass


# --------------------------------------------------------------------------- helpers

def _fy(day):
    return FinancialYear.for_date(day)


def take_number(doc_type: str, day) -> tuple[str, str]:
    fy = _fy(day)
    prefix = CompanyProfile.get().invoice_prefix if doc_type == T.INVOICE else Document.PREFIXES.get(doc_type, "RC")
    serial = NumberSeries.take(f"billing:{doc_type}", fy.code)
    return f"{prefix}/{fy.code}/{serial:04d}", fy.code


def party_address(party) -> str:
    parts = [party.billing_address_line_1, party.billing_address_line_2, party.billing_city, party.billing_state, party.billing_pincode]
    return ", ".join(p for p in parts if p)


def snapshot_party(doc: Document, party, *, contact_name="", contact_phone="", contact_email=""):
    company = CompanyProfile.get()
    doc.customer = party
    doc.party_name = party.company_name or party.party_name
    doc.party_gstin = party.gst_number if party.gst_registered else ""
    doc.party_address = party_address(party)
    doc.party_state = party.state_code
    doc.customer_category = party.customer_category
    doc.contact_name = contact_name or party.contact_person
    doc.contact_phone = contact_phone or party.phone_number
    doc.contact_email = contact_email or party.email
    doc.supplier_state = company.state_code
    doc.place_of_supply = engine.place_of_supply(company.state_code, doc.party_gstin, doc.party_state)
    doc.is_interstate = engine.is_interstate(doc.supplier_state, doc.place_of_supply)
    doc.tax_applicable = company.charges_gst


def _default_dates(doc: Document, party):
    company = CompanyProfile.get()
    if doc.doc_type == T.INVOICE:
        doc.due_date = doc.date + datetime.timedelta(days=party.credit_days if party.credit_days is not None else company.invoice_due_days)
    elif doc.doc_type in (T.QUOTATION, T.PROFORMA):
        doc.valid_until = doc.date + datetime.timedelta(days=company.quotation_valid_days)


@dataclass
class LineData:
    description: str
    qty: Decimal
    rate: Decimal
    gst_rate: Decimal
    item: object = None
    test_job: object = None
    sac_hsn: str = ""
    unit: str = "nos"
    discount_pct: Decimal = ZERO
    discount_amount: Decimal = ZERO


def _require_draft(doc):
    if not doc.is_draft:
        raise BillingError("Only draft documents can be changed. Cancel and re-issue, or raise a credit note.")


# --------------------------------------------------------------------------- drafts

@transaction.atomic
def create_draft(doc_type, party, *, user, date=None, lines=(), bill_discount=ZERO, sample_request=None,
                 contact=None, customer_reference="", notes="", price_includes_tax=False, original_invoice=None) -> Document:
    doc = Document(doc_type=doc_type, date=date or timezone.localdate(), created_by=user, updated_by=user,
                   sample_request=sample_request, customer_reference=customer_reference[:120], notes=notes,
                   price_includes_tax=price_includes_tax, original_invoice=original_invoice,
                   terms=CompanyProfile.get().default_terms if doc_type != T.CREDIT_NOTE else "")
    snapshot_party(doc, party, **(contact or {}))
    _default_dates(doc, party)
    if original_invoice is not None:  # credit note keeps the invoice's tax position
        for field in ("party_name", "party_gstin", "party_address", "party_state", "supplier_state", "place_of_supply",
                      "is_interstate", "tax_applicable", "price_includes_tax"):
            setattr(doc, field, getattr(original_invoice, field))
    doc.save()
    set_lines(doc, lines, bill_discount=bill_discount, user=user)
    return doc


@transaction.atomic
def set_lines(doc: Document, lines, *, bill_discount=ZERO, user=None, price_includes_tax=None):
    """Replace a draft's lines and recompute every amount."""
    _require_draft(doc)
    if price_includes_tax is not None:
        doc.price_includes_tax = price_includes_tax
    doc.lines.all().delete()
    for position, data in enumerate(lines):
        item = data.item
        Line.objects.create(
            document=doc, customer_id=doc.customer_id, position=position, item=item, test_job=data.test_job,
            description=data.description[:300], sac_hsn=(data.sac_hsn or (item.hsn_sac if item else ""))[:12],
            qty=data.qty, unit=(data.unit or "nos")[:12], rate=data.rate, gst_rate=data.gst_rate,
            discount_pct=data.discount_pct or ZERO, discount_amount=data.discount_amount or ZERO, created_by=user,
        )
    doc.bill_discount = engine.money(bill_discount or ZERO)
    recalculate(doc, user=user)
    return doc


def recalculate(doc: Document, *, user=None):
    lines = list(doc.lines.all())
    try:
        result = engine.compute(
            [engine.LineIn(qty=l.qty, rate=l.rate, gst_rate=l.gst_rate, discount_pct=l.discount_pct, discount_amount=l.discount_amount) for l in lines],
            interstate=doc.is_interstate, inclusive=doc.price_includes_tax, bill_discount=doc.bill_discount,
            tax_applicable=doc.tax_applicable,
        )
    except TaxError as error:
        raise BillingError(str(error)) from error
    for line, out in zip(lines, result.lines):
        line.taxable, line.cgst, line.sgst, line.igst, line.total = out.taxable, out.cgst, out.sgst, out.igst, out.total
        if not doc.tax_applicable:
            line.gst_rate = ZERO
        line.save(update_fields=["taxable", "cgst", "sgst", "igst", "total", "gst_rate", "updated_at"])
    for field in ("subtotal", "line_discount", "bill_discount", "taxable", "cgst", "sgst", "igst", "round_off", "total"):
        setattr(doc, field, getattr(result, field))
    doc.balance_due = doc.total if doc.doc_type == T.INVOICE else ZERO
    doc.updated_by = user or doc.updated_by
    doc.save()
    return result


def discard_draft(doc: Document, user):
    _require_draft(doc)
    audit.record(AuditLog.Action.DELETE, doc, changes={"draft": doc.get_doc_type_display(), "total": doc.total})
    doc.lines.all().delete()
    doc.delete()


# --------------------------------------------------------------------------- from a sample request

def billable_jobs(sample_request):
    from apps.lab.models import TestJob
    billed = Line.objects.filter(bills_job=True).values("test_job_id")
    return (TestJob.objects.filter(sample__request=sample_request).exclude(status__in=TestJob.CLOSED_WITHOUT_REPORT)
            .exclude(pk__in=billed).select_related("sample", "test_type__item").order_by("sample__sample_code", "job_code"))


def lines_for_request(sample_request, category) -> list[LineData]:
    lines = []
    for job in billable_jobs(sample_request):
        item = job.test_type.item
        if item is None:
            raise BillingError(f"Test type {job.test_type.code} has no billable item. Link one under Test types first.")
        lines.append(LineData(
            description=f"{job.test_name} — {job.sample.sample_code} ({job.sample.material})", qty=Decimal("1"),
            rate=item.price_for(category), gst_rate=item.tax_rate, item=item, test_job=job, sac_hsn=item.hsn_sac, unit="test",
        ))
    return lines


def from_sample_request(sample_request, doc_type, user) -> Document:
    party = sample_request.customer
    category = sample_request.applicant_category or party.customer_category
    lines = lines_for_request(sample_request, category)
    if not lines:
        raise BillingError("Every analysis on this request is already invoiced (or cancelled).")
    inclusive = all(l.item.price_includes_tax for l in lines)
    contact = {"contact_name": sample_request.contact_name, "contact_phone": sample_request.mobile, "contact_email": sample_request.email}
    doc = create_draft(doc_type, party, user=user, lines=lines, sample_request=sample_request, contact=contact,
                       customer_reference=sample_request.customer_reference or sample_request.request_no, price_includes_tax=inclusive)
    if sample_request.applicant_category and sample_request.applicant_category != doc.customer_category:
        doc.customer_category = sample_request.applicant_category
        doc.save(update_fields=["customer_category", "updated_at"])
    return doc


# --------------------------------------------------------------------------- issue / post

def _post_invoice(doc: Document, user, *, credit_note=False) -> Voucher:
    party, sign = doc.customer, (-1 if credit_note else 1)
    acc = ledger.system_account
    lines = [
        ledger.Line(acc(Account.Kind.DEBTORS), debit=sign * doc.total, party=party),
        ledger.Line(acc(Account.Kind.INCOME), credit=sign * doc.taxable),
        ledger.Line(acc(Account.Kind.CGST), credit=sign * doc.cgst),
        ledger.Line(acc(Account.Kind.SGST), credit=sign * doc.sgst),
        ledger.Line(acc(Account.Kind.IGST), credit=sign * doc.igst),
        ledger.Line(acc(Account.Kind.ROUND_OFF), credit=sign * doc.round_off),
    ]
    vtype = Voucher.Type.CREDIT_NOTE if credit_note else Voucher.Type.INVOICE
    return ledger.post(vtype, doc.date, lines, reference=doc.number, source=doc, user=user,
                       narration=f"{doc.title} {doc.number} to {doc.party_name}")


@transaction.atomic
def issue(doc: Document, user) -> Document:
    doc = Document.objects.select_for_update().get(pk=doc.pk)
    _require_draft(doc)
    if not doc.lines.exists():
        raise BillingError("Add at least one line before issuing.")
    if doc.total <= 0 and doc.doc_type in Document.POSTS_TO_LEDGER:
        raise BillingError("The total must be more than zero.")
    company = CompanyProfile.get()
    if doc.doc_type in Document.POSTS_TO_LEDGER and company.charges_gst and not company.gstin:
        raise BillingError("Enter the company GSTIN under Settings → Company before issuing tax invoices.")
    try:
        ledger.ensure_open(doc.date)
    except ledger.PeriodLocked as error:
        raise BillingError(str(error)) from error
    if doc.doc_type == T.CREDIT_NOTE:
        _check_credit_note(doc)
    doc.number, doc.fy_code = take_number(doc.doc_type, doc.date)
    doc.status, doc.issued_at, doc.updated_by = S.ISSUED, timezone.now(), user
    if doc.doc_type == T.INVOICE:
        try:
            with transaction.atomic():
                doc.lines.filter(test_job__isnull=False).update(bills_job=True)
        except IntegrityError:
            raise BillingError("One of these analyses is already on another invoice.")
        doc.balance_due = doc.total
    doc.save()
    if doc.doc_type in Document.POSTS_TO_LEDGER:
        doc.voucher = _post_invoice(doc, user, credit_note=doc.doc_type == T.CREDIT_NOTE)
        doc.save(update_fields=["voucher", "updated_at"])
    if doc.doc_type == T.CREDIT_NOTE:
        original = Document.objects.select_for_update().get(pk=doc.original_invoice_id)
        original.amount_credited += doc.total
        refresh_status(original)
    if doc.converted_from_id:
        Document.objects.filter(pk=doc.converted_from_id).update(status=S.CONVERTED, updated_at=timezone.now())
    from apps.stock import services as stock
    stock.on_invoice_issued(doc, user)
    audit.record(AuditLog.Action.STATUS, doc, changes={"status": ["draft", "issued"], "number": doc.number, "total": doc.total})
    if doc.doc_type == T.INVOICE and doc.sample_request_id:
        _apply_request_advances(doc, user)
        doc.refresh_from_db()
    return doc


def _apply_request_advances(doc: Document, user):
    """Money already verified for this sample request (an advance) settles its invoice automatically."""
    payments = Payment.objects.filter(sample_request_id=doc.sample_request_id, customer_id=doc.customer_id,
                                      status=Payment.Status.POSTED).order_by("date", "number")
    for payment in payments:
        doc.refresh_from_db(fields=["balance_due", "status"])
        amount = min(payment.unallocated, doc.balance_due)
        if amount > 0 and doc.is_open:
            apply_advance(payment, doc, amount, user, date=max(doc.date, payment.date))


def _check_credit_note(doc):
    original = doc.original_invoice
    if original is None or original.doc_type != T.INVOICE or original.status in (S.DRAFT, S.CANCELLED):
        raise BillingError("A credit note must refer to an issued, not cancelled, tax invoice.")
    if original.customer_id != doc.customer_id:
        raise BillingError("The credit note and the invoice must be for the same customer.")
    room = original.total - original.amount_credited
    if doc.total > room:
        raise BillingError(f"This credit note (₹{doc.total}) is more than what is left to credit on {original.number} (₹{room}).")


def refresh_status(invoice: Document):
    """Recompute paid / balance from receipts and credit notes. Invoices only."""
    if invoice.doc_type != T.INVOICE or invoice.status in (S.DRAFT, S.CANCELLED):
        invoice.save()
        return invoice
    paid = invoice.allocations.filter(payment__status=Payment.Status.POSTED).aggregate(s=Sum("amount"))["s"] or ZERO
    invoice.amount_paid = paid
    invoice.balance_due = max(invoice.total - paid - invoice.amount_credited, ZERO)
    if invoice.balance_due == 0:
        invoice.status = S.PAID
    elif paid + invoice.amount_credited > 0:
        invoice.status = S.PARTLY_PAID
    else:
        invoice.status = S.ISSUED
    invoice.save()
    return invoice


# --------------------------------------------------------------------------- convert / credit note / cancel

ALLOWED_CONVERSIONS = {T.QUOTATION: (T.PROFORMA, T.SALE_ORDER, T.INVOICE), T.PROFORMA: (T.INVOICE,),
                       T.SALE_ORDER: (T.DELIVERY_CHALLAN, T.INVOICE), T.DELIVERY_CHALLAN: (T.INVOICE,)}


@transaction.atomic
def convert(doc: Document, to_type: str, user) -> Document:
    if to_type not in ALLOWED_CONVERSIONS.get(doc.doc_type, ()):
        raise BillingError(f"A {doc.get_doc_type_display().lower()} cannot be converted to that.")
    if doc.status not in (S.ISSUED,):
        raise BillingError("Only an issued quotation, proforma, sale order or challan can be converted.")
    lines = [LineData(l.description, l.qty, l.rate, l.gst_rate, l.item, l.test_job, l.sac_hsn, l.unit, l.discount_pct, l.discount_amount)
             for l in doc.lines.select_related("item", "test_job")]
    new = create_draft(to_type, doc.customer, user=user, lines=lines, bill_discount=doc.bill_discount,
                       sample_request=doc.sample_request, customer_reference=doc.customer_reference, notes=doc.notes,
                       price_includes_tax=doc.price_includes_tax,
                       contact={"contact_name": doc.contact_name, "contact_phone": doc.contact_phone, "contact_email": doc.contact_email})
    new.converted_from = doc
    new.customer_category = doc.customer_category
    new.save(update_fields=["converted_from", "customer_category", "updated_at"])
    return new


@transaction.atomic
def credit_note_for(invoice: Document, lines, *, reason, user, date=None) -> Document:
    if invoice.doc_type != T.INVOICE or invoice.status in (S.DRAFT, S.CANCELLED):
        raise BillingError("Credit notes can only be raised against an issued invoice.")
    doc = create_draft(T.CREDIT_NOTE, invoice.customer, user=user, date=date, lines=lines, original_invoice=invoice,
                       sample_request=invoice.sample_request, customer_reference=invoice.number)
    doc.reason = reason[:200]
    doc.save(update_fields=["reason", "updated_at"])
    return doc


def lines_of(doc) -> list[LineData]:
    return [LineData(l.description, l.qty, l.rate, l.gst_rate, l.item, None, l.sac_hsn, l.unit, l.discount_pct, l.discount_amount)
            for l in doc.lines.select_related("item")]


@transaction.atomic
def cancel(doc: Document, reason: str, user) -> Document:
    doc = Document.objects.select_for_update().get(pk=doc.pk)
    if doc.is_draft:
        raise BillingError("Drafts are discarded, not cancelled.")
    if doc.status == S.CANCELLED:
        raise BillingError("Already cancelled.")
    if not reason.strip():
        raise BillingError("Give a reason for cancelling.")
    if doc.doc_type == T.INVOICE:
        if doc.allocations.filter(payment__status=Payment.Status.POSTED).exists():
            raise BillingError("Remove or cancel the receipts against this invoice first.")
        if doc.credit_notes.exclude(status__in=[S.DRAFT, S.CANCELLED]).exists():
            raise BillingError("Cancel the credit notes raised against this invoice first.")
    if doc.doc_type == T.DELIVERY_CHALLAN and doc.status == S.CONVERTED:
        raise BillingError("This challan is already on an invoice. Cancel the invoice instead, or record a credit note.")
    old_status = doc.status
    if doc.voucher_id:
        try:
            ledger.reverse(doc.voucher, timezone.localdate(), user=user, narration=f"Cancelled {doc.number}: {reason}")
        except ledger.PeriodLocked as error:
            raise BillingError(str(error)) from error
    doc.lines.update(bills_job=False)
    doc.status, doc.cancelled_at, doc.cancel_reason, doc.balance_due, doc.updated_by = S.CANCELLED, timezone.now(), reason[:200], ZERO, user
    doc.save()
    if doc.doc_type == T.CREDIT_NOTE and doc.original_invoice_id:
        original = Document.objects.select_for_update().get(pk=doc.original_invoice_id)
        original.amount_credited -= doc.total
        refresh_status(original)
    from apps.stock import services as stock
    stock.on_document_cancelled(doc, user)
    audit.record(AuditLog.Action.STATUS, doc, changes={"status": [old_status, "cancelled"], "reason": reason[:200]})
    return doc


# --------------------------------------------------------------------------- payments

def money_accounts():
    return Account.objects.filter(kind__in=[Account.Kind.CASH, Account.Kind.BANK], is_active=True, is_deleted=False).order_by("code")


def open_invoices(customer):
    return Document.objects.filter(customer=customer, doc_type=T.INVOICE, status__in=[S.ISSUED, S.PARTLY_PAID]).order_by("date", "number")


def available_advance(customer) -> Decimal:
    total = ZERO
    for payment in Payment.objects.filter(customer=customer, status=Payment.Status.POSTED).prefetch_related("allocations"):
        total += payment.unallocated
    return total


@transaction.atomic
def record_payment(customer, *, date, mode, account, amount, tds_amount=ZERO, reference="", allocations=(), user=None,
                   cheque_no="", cheque_date=None, sample_request=None, slip=None, notes="") -> Payment:
    amount, tds_amount = engine.money(amount or 0), engine.money(tds_amount or 0)
    if amount < 0 or tds_amount < 0 or amount + tds_amount <= 0:
        raise BillingError("Enter the amount received (and any TDS deducted).")
    if account.kind not in (Account.Kind.CASH, Account.Kind.BANK):
        raise BillingError("Choose a cash or bank account.")
    clean, allocated = [], ZERO
    for document, value in allocations:
        value = engine.money(value or 0)
        if value <= 0:
            continue
        document = Document.objects.select_for_update().get(pk=document.pk)
        if document.customer_id != customer.pk or document.doc_type != T.INVOICE or not document.is_open:
            raise BillingError(f"{document} is not an open invoice of this customer.")
        if value > document.balance_due:
            raise BillingError(f"₹{value} is more than the balance due on {document.number} (₹{document.balance_due}).")
        clean.append((document, value))
        allocated += value
    if allocated > amount + tds_amount:
        raise BillingError("You have allocated more than was received plus TDS.")
    number, fy_code = take_number("receipt", date)
    payment = Payment.objects.create(
        customer=customer, number=number, fy_code=fy_code, date=date, mode=mode, account=account, amount=amount,
        tds_amount=tds_amount, reference=reference[:60], cheque_no=cheque_no[:20], cheque_date=cheque_date,
        sample_request=sample_request, slip=slip, notes=notes, created_by=user, updated_by=user,
    )
    acc = ledger.system_account
    try:
        payment.voucher = ledger.post(Voucher.Type.RECEIPT, date, [
            ledger.Line(account, debit=amount),
            ledger.Line(acc(Account.Kind.TDS), debit=tds_amount, party=customer),
            ledger.Line(acc(Account.Kind.DEBTORS), credit=allocated, party=customer),
            ledger.Line(acc(Account.Kind.ADVANCES), credit=amount + tds_amount - allocated, party=customer),
        ], reference=number, source=payment, user=user, narration=f"Receipt {number} from {customer.party_name} ({payment.get_mode_display()})")
    except ledger.PeriodLocked as error:
        raise BillingError(str(error)) from error
    payment.save(update_fields=["voucher", "updated_at"])
    for document, value in clean:
        Allocation.objects.create(payment=payment, document=document, customer=customer, amount=value, date=date, created_by=user)
        refresh_status(document)
    return payment


@transaction.atomic
def apply_advance(payment: Payment, document: Document, amount, user, date=None) -> Allocation:
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    document = Document.objects.select_for_update().get(pk=document.pk)
    amount, date = engine.money(amount), date or timezone.localdate()
    if payment.status != Payment.Status.POSTED or payment.customer_id != document.customer_id:
        raise BillingError("Use a posted receipt of the same customer.")
    if document.doc_type != T.INVOICE or not document.is_open:
        raise BillingError("Choose an open invoice.")
    if amount <= 0 or amount > payment.unallocated or amount > document.balance_due:
        raise BillingError(f"Enter up to ₹{min(payment.unallocated, document.balance_due)}.")
    acc = ledger.system_account
    try:
        voucher = ledger.post(Voucher.Type.ADJUSTMENT, date, [
            ledger.Line(acc(Account.Kind.ADVANCES), debit=amount, party=payment.customer),
            ledger.Line(acc(Account.Kind.DEBTORS), credit=amount, party=payment.customer),
        ], reference=document.number, source=payment, user=user, narration=f"Advance {payment.number} applied to {document.number}")
    except ledger.PeriodLocked as error:
        raise BillingError(str(error)) from error
    allocation = Allocation.objects.create(payment=payment, document=document, customer=payment.customer, amount=amount,
                                           date=date, voucher=voucher, created_by=user)
    refresh_status(document)
    return allocation


@transaction.atomic
def cancel_payment(payment: Payment, reason: str, user) -> Payment:
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status == Payment.Status.CANCELLED:
        raise BillingError("Already cancelled.")
    if not reason.strip():
        raise BillingError("Give a reason for cancelling.")
    today = timezone.localdate()
    try:
        for allocation in payment.allocations.exclude(voucher=None).select_related("voucher"):
            ledger.reverse(allocation.voucher, today, user=user, narration=f"Receipt {payment.number} cancelled")
        ledger.reverse(payment.voucher, today, user=user, narration=f"Receipt {payment.number} cancelled: {reason}")
    except ledger.PeriodLocked as error:
        raise BillingError(str(error)) from error
    payment.status, payment.cancelled_at, payment.cancel_reason, payment.updated_by = Payment.Status.CANCELLED, timezone.now(), reason[:200], user
    payment.save()
    for document in Document.objects.filter(allocations__payment=payment).distinct():
        refresh_status(document)
    audit.record(AuditLog.Action.STATUS, payment, changes={"status": ["posted", "cancelled"], "reason": reason[:200]})
    return payment


def payment_status_for_request(sample_request) -> str:
    """Badge for lab/intake pages: '', 'declared', 'verified', 'invoiced', 'paid'."""
    invoices = Document.objects.filter(sample_request=sample_request, doc_type=T.INVOICE).exclude(status__in=[S.DRAFT, S.CANCELLED])
    if invoices.exists():
        return "paid" if not invoices.exclude(status=S.PAID).exists() else "invoiced"
    if Payment.objects.filter(sample_request=sample_request, status=Payment.Status.POSTED).exists():
        return "verified"
    if sample_request.payment_reference or sample_request.payment_slip_id:
        return "declared"
    return ""
