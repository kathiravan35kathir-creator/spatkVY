"""Stock operations. The only code that writes Movement rows.

Rules (PLAN.md §13.5):
- Only items with item_type=product and track_inventory=True move stock; tests and services never do.
- Negative stock is allowed (a warning on screen), so billing is never blocked by stock counts.
- Cancelling a document writes reversing movements; nothing is deleted.
"""
import datetime
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.core import audit
from apps.core.models import AuditLog
from apps.items.models import Item

from .models import Batch, Godown, Movement, SerialNumber

ZERO = Decimal("0")
QTY = DecimalField(max_digits=14, decimal_places=3)
K = Movement.Kind


class StockError(ValueError):
    pass


def tracked(item) -> bool:
    return item is not None and item.item_type == Item.ItemType.PRODUCT and item.track_inventory and not item.is_deleted


def tracked_items():
    return Item.objects.filter(item_type=Item.ItemType.PRODUCT, track_inventory=True, is_deleted=False)


def default_godown() -> Godown:
    godown = Godown.objects.filter(is_default=True, is_deleted=False).first()
    if godown is None:
        godown = Godown.objects.filter(is_deleted=False).order_by("created_at").first()
    if godown is None:
        godown = Godown.objects.create(name="Main", is_default=True)
    return godown


def _sum(qs):
    return qs.aggregate(q=Coalesce(Sum("qty"), Value(ZERO), output_field=QTY))["q"]


def on_hand(item, *, godown=None, batch=None, upto=None) -> Decimal:
    qs = Movement.objects.filter(item=item)
    if godown is not None:
        qs = qs.filter(godown=godown)
    if batch is not None:
        qs = qs.filter(batch=batch)
    if upto is not None:
        qs = qs.filter(date__lte=upto)
    return _sum(qs)


def average_cost(item) -> Decimal:
    """Weighted average rate of stock received (opening and purchases); falls back to the item's purchase price."""
    ins = Movement.objects.filter(item=item, kind__in=[K.OPENING, K.PURCHASE], qty__gt=0, reversed_by__isnull=True, rate__gt=0)
    qty = value = ZERO
    for m in ins.only("qty", "rate"):
        qty += m.qty
        value += m.qty * m.rate
    return (value / qty).quantize(Decimal("0.01")) if qty else item.purchase_price


# --------------------------------------------------------------------------- writing movements

def _write(item, godown, qty, *, kind, date, rate=ZERO, batch=None, source_type="", source_id=None, reference="", note="", user=None,
           reverses=None):
    return Movement.objects.create(item=item, godown=godown, batch=batch, qty=qty, rate=rate, kind=kind, date=date, source_type=source_type,
                                   source_id=source_id, reference=reference[:60], note=note[:200], created_by=user, reverses=reverses)


def _fefo(item, godown, qty):
    """Split an outgoing qty across batches with stock, earliest expiry first. Any remainder is unbatched."""
    parts, left = [], qty
    batches = Batch.objects.filter(item=item, is_deleted=False).order_by(Coalesce("expiry_date", Value(datetime.date(9999, 12, 31))), "created_at")
    for batch in batches:
        if left <= 0:
            break
        available = on_hand(item, godown=godown, batch=batch)
        if available <= 0:
            continue
        take = min(available, left)
        parts.append((batch, take))
        left -= take
    if left > 0:
        parts.append((None, left))
    return parts


@dataclass
class StockLine:
    item: object
    qty: Decimal
    rate: Decimal = ZERO


@transaction.atomic
def post_lines(lines, *, kind, direction, date, source_type, source_id, reference="", user=None, godown=None):
    """Move stock for document lines. direction +1 = in, -1 = out. Untracked items are skipped."""
    godown = godown or default_godown()
    written = []
    for line in lines:
        if not tracked(line.item) or not line.qty:
            continue
        qty = Decimal(line.qty)
        if direction > 0:
            batch = None
            if line.item.track_batches:
                batch, _ = Batch.objects.get_or_create(item=line.item, number=(reference or "NO-BATCH")[:40], defaults={"created_by": user})
            written.append(_write(line.item, godown, qty, kind=kind, date=date, rate=line.rate, batch=batch, source_type=source_type,
                                  source_id=source_id, reference=reference, user=user))
        else:
            parts = _fefo(line.item, godown, qty) if line.item.track_batches else [(None, qty)]
            for batch, part in parts:
                written.append(_write(line.item, godown, -part, kind=kind, date=date, rate=line.rate, batch=batch, source_type=source_type,
                                      source_id=source_id, reference=reference, user=user))
    return written


@transaction.atomic
def reverse_source(source_type, source_id, *, user=None, date=None, note="Cancelled"):
    date = date or timezone.localdate()
    out = []
    for m in Movement.objects.select_for_update(of=("self",)).filter(source_type=source_type, source_id=source_id, reverses__isnull=True,
                                                         reversed_by__isnull=True):
        out.append(_write(m.item, m.godown, -m.qty, kind=K.REVERSAL, date=date, rate=m.rate, batch=m.batch, source_type=source_type,
                          source_id=source_id, reference=m.reference, note=note, user=user, reverses=m))
    return out


def has_movements(source_type, source_id) -> bool:
    return Movement.objects.filter(source_type=source_type, source_id=source_id).exists()


# --------------------------------------------------------------------------- document hooks (called inside the document's transaction)

def on_invoice_issued(doc, user):
    from apps.billing.models import Document
    T = Document.Type
    kinds = {T.INVOICE: (K.SALE, -1), T.CREDIT_NOTE: (K.SALE_RETURN, 1)}
    challan = getattr(T, "DELIVERY_CHALLAN", None)
    if challan:
        kinds[challan] = (K.CHALLAN, -1)
    if doc.doc_type not in kinds:
        return
    if doc.doc_type == T.INVOICE and doc.converted_from_id and has_movements("billing.document", doc.converted_from_id):
        return  # goods already left on the delivery challan
    kind, direction = kinds[doc.doc_type]
    lines = [StockLine(l.item, l.qty, l.rate) for l in doc.lines.select_related("item")]
    post_lines(lines, kind=kind, direction=direction, date=doc.date, source_type="billing.document", source_id=doc.pk,
               reference=doc.number or "", user=user)


def on_document_cancelled(doc, user):
    reverse_source("billing.document", doc.pk, user=user, note=f"Cancelled {doc.number}")
    SerialNumber.objects.filter(document=doc, status=SerialNumber.Status.SOLD).update(status=SerialNumber.Status.IN_STOCK, document=None,
                                                                                    updated_at=timezone.now())


def on_bill_posted(bill, user):
    from apps.purchases.models import Bill
    kind, direction = (K.PURCHASE, 1) if bill.doc_type == Bill.Type.BILL else (K.PURCHASE_RETURN, -1)
    lines = [StockLine(l.item, l.qty, (l.taxable / l.qty).quantize(Decimal("0.01")) if l.qty else l.rate) for l in bill.lines.select_related("item")]
    post_lines(lines, kind=kind, direction=direction, date=bill.date, source_type="purchases.bill", source_id=bill.pk,
               reference=bill.number or "", user=user)


def on_bill_cancelled(bill, user):
    reverse_source("purchases.bill", bill.pk, user=user, note=f"Cancelled {bill.number}")


def shortfalls(doc):
    """Tracked items on a draft invoice / challan whose qty is more than the stock on hand: [(item, needed, on_hand)]."""
    need = defaultdict(lambda: ZERO)
    items = {}
    for line in doc.lines.select_related("item"):
        if tracked(line.item):
            need[line.item.pk] += line.qty
            items[line.item.pk] = line.item
    out = []
    for pk, qty in need.items():
        have = on_hand(items[pk])
        if qty > have:
            out.append((items[pk], qty, have))
    return out


# --------------------------------------------------------------------------- manual operations

def _check_item(item):
    if not tracked(item):
        raise StockError(f"“{item.name}” does not track stock. Turn on “Track inventory” for a product item first.")


@transaction.atomic
def adjust(item, qty, *, reason, user, godown=None, batch=None, rate=None, date=None):
    """Add (qty > 0) or remove (qty < 0) stock: count corrections, damage, samples used in the lab."""
    _check_item(item)
    qty = Decimal(qty)
    if qty == 0:
        raise StockError("Enter a quantity other than zero.")
    if not reason.strip():
        raise StockError("Give a reason.")
    if batch is not None and batch.item_id != item.pk:
        raise StockError("That batch belongs to another item.")
    m = _write(item, godown or default_godown(), qty, kind=K.ADJUSTMENT, date=date or timezone.localdate(),
               rate=average_cost(item) if rate is None else rate, batch=batch, source_type="stock.adjustment", note=reason, user=user)
    audit.record(AuditLog.Action.CREATE, m, changes={"item": item.name, "qty": str(qty), "reason": reason[:200]})
    return m


@transaction.atomic
def transfer(item, qty, *, from_godown, to_godown, user, batch=None, date=None, note=""):
    _check_item(item)
    qty = Decimal(qty)
    if qty <= 0:
        raise StockError("Enter a quantity more than zero.")
    if from_godown.pk == to_godown.pk:
        raise StockError("Choose two different godowns.")
    available = on_hand(item, godown=from_godown, batch=batch)
    if qty > available:
        raise StockError(f"Only {available.normalize():f} {item.unit} in {from_godown.name}.")
    date = date or timezone.localdate()
    import uuid
    ref = uuid.uuid4()
    rate = average_cost(item)
    out = _write(item, from_godown, -qty, kind=K.TRANSFER, date=date, rate=rate, batch=batch, source_type="stock.transfer", source_id=ref,
                 note=note or f"To {to_godown.name}", user=user)
    _write(item, to_godown, qty, kind=K.TRANSFER, date=date, rate=rate, batch=batch, source_type="stock.transfer", source_id=ref,
           note=note or f"From {from_godown.name}", user=user)
    return out


@transaction.atomic
def post_opening(item, *, user, date=None, godown=None):
    """Post Item.opening_stock as a movement (replaces an earlier opening for the item)."""
    _check_item(item)
    date = date or timezone.localdate()
    reverse_source("stock.opening", item.pk, user=user, date=date, note="Opening stock replaced")
    if item.opening_stock <= 0:
        return None
    return _write(item, godown or default_godown(), item.opening_stock, kind=K.OPENING, date=date, rate=item.purchase_price,
                  source_type="stock.opening", source_id=item.pk, reference="Opening", user=user)


def opening_posted(item):
    return Movement.objects.filter(source_type="stock.opening", source_id=item.pk, reverses__isnull=True, reversed_by__isnull=True).first()


@transaction.atomic
def add_serials(item, serials, *, user, godown=None):
    if not item.track_serials:
        raise StockError("Turn on “Track serial numbers” for this item first.")
    added, skipped = [], []
    for raw in serials:
        serial = raw.strip()[:60]
        if not serial:
            continue
        if SerialNumber.objects.filter(item=item, serial=serial).exists():
            skipped.append(serial)
            continue
        added.append(SerialNumber.objects.create(item=item, serial=serial, godown=godown or default_godown(), created_by=user))
    return added, skipped


@transaction.atomic
def set_serial_status(serial: SerialNumber, status, *, user, document=None, note=""):
    if status not in SerialNumber.Status.values:
        raise StockError("Unknown status.")
    if status == SerialNumber.Status.SOLD and document is None:
        raise StockError("Choose the invoice it was sold on.")
    serial.status, serial.document, serial.note, serial.updated_by = status, document if status == SerialNumber.Status.SOLD else None, note[:200], user
    serial.save()
    return serial


# --------------------------------------------------------------------------- reports

def summary(*, godown=None, query="", low_only=False):
    """[{item, qty, value, rate, low}] for every tracked item."""
    qs = Movement.objects.all()
    if godown is not None:
        qs = qs.filter(godown=godown)
    totals = dict(qs.values("item").annotate(q=Coalesce(Sum("qty"), Value(ZERO), output_field=QTY)).values_list("item", "q"))
    items = tracked_items().order_by("name")
    if query:
        items = items.filter(Q(name__icontains=query) | Q(sku__icontains=query) | Q(barcode=query) | Q(category__icontains=query))
    rows = []
    for item in items:
        qty = totals.get(item.pk, ZERO)
        rate = average_cost(item)
        low = item.reorder_level > 0 and qty <= item.reorder_level
        if low_only and not low:
            continue
        rows.append({"item": item, "qty": qty, "rate": rate, "value": (qty * rate).quantize(Decimal("0.01")) if qty > 0 else ZERO, "low": low,
                     "negative": qty < 0})
    return rows


def stock_card(item, start, end, godown=None):
    qs = Movement.objects.filter(item=item)
    if godown is not None:
        qs = qs.filter(godown=godown)
    opening = _sum(qs.filter(date__lt=start))
    running, rows = opening, []
    for m in qs.filter(date__range=(start, end)).select_related("godown", "batch").order_by("date", "created_at"):
        running += m.qty
        rows.append({"m": m, "balance": running})
    return {"opening": opening, "rows": rows, "closing": running}


def batches(*, expiring_within=None):
    today = timezone.localdate()
    out = []
    qs = Batch.objects.filter(is_deleted=False).select_related("item").order_by(Coalesce("expiry_date", Value(datetime.date(9999, 12, 31))))
    for b in qs:
        qty = on_hand(b.item, batch=b)
        if qty <= 0 and expiring_within is not None:
            continue
        days = (b.expiry_date - today).days if b.expiry_date else None
        if expiring_within is not None and (days is None or days > expiring_within):
            continue
        out.append({"batch": b, "qty": qty, "days": days, "expired": days is not None and days < 0})
    return out


def find_item(code):
    """Barcode / SKU lookup for scanners and the POS screen."""
    code = (code or "").strip()
    if not code:
        return None
    return Item.objects.filter(is_deleted=False, is_active=True).filter(Q(barcode=code) | Q(sku__iexact=code)).first()
