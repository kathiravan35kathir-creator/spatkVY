"""Stock screens. Business rules live in services.py."""
import datetime
import json
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.exports import xlsx_response
from apps.items.models import Item

from . import barcode, services
from .forms import AdjustForm, BatchForm, GodownForm, SerialsForm, TransferForm
from .models import Batch, Godown, Movement, SerialNumber
from .services import StockError

VIEW = permission_required("stock.view_movement", raise_exception=True)


def _ctx(tab="", **extra):
    return {"active_module": "stock", "tab": tab, **extra}


def _date(value, default):
    try:
        return datetime.date.fromisoformat(value) if value else default
    except ValueError:
        return default


@VIEW
def dashboard(request):
    godown = Godown.objects.filter(pk=request.GET.get("godown")).first() if request.GET.get("godown") else None
    query = request.GET.get("q", "").strip()
    low_only = request.GET.get("low") == "1"
    rows = services.summary(godown=godown, query=query, low_only=low_only)
    if request.GET.get("export") == "xlsx":
        return xlsx_response("stock-summary", ["SKU", "Item", "Category", "Unit", "In stock", "Reorder level", "Avg cost", "Value"],
                             [[r["item"].sku, r["item"].name, r["item"].category, r["item"].unit, r["qty"], r["item"].reorder_level, r["rate"], r["value"]]
                              for r in rows], "Stock")
    everything = rows if not (query or low_only) else services.summary(godown=godown)
    return render(request, "stock/dashboard.html", _ctx(
        page_title="Stock", rows=rows, godowns=Godown.objects.filter(is_deleted=False), godown=godown, q=query, low_only=low_only,
        total_value=sum((r["value"] for r in everything), Decimal("0")), item_count=len(everything),
        low_count=sum(1 for r in everything if r["low"]), negative_count=sum(1 for r in everything if r["negative"]),
        expiring=len(services.batches(expiring_within=30)), recent=Movement.objects.select_related("item", "godown").order_by("-created_at")[:10],
    ))


@VIEW
def item_card(request, pk):
    item = get_object_or_404(Item, pk=pk)
    today = timezone.localdate()
    start, end = _date(request.GET.get("from"), today - datetime.timedelta(days=90)), _date(request.GET.get("to"), today)
    data = services.stock_card(item, start, end)
    by_godown = [(g, services.on_hand(item, godown=g)) for g in Godown.objects.filter(is_deleted=False)]
    if request.GET.get("export") == "xlsx":
        rows = [[start, "Opening", "", "", "", data["opening"]]]
        rows += [[r["m"].date, r["m"].get_kind_display(), r["m"].reference, r["m"].godown.name, r["m"].qty, r["balance"]] for r in data["rows"]]
        return xlsx_response(f"stock-card-{item.sku}", ["Date", "Movement", "Reference", "Godown", "Qty", "Balance"], rows, "Stock card")
    return render(request, "stock/item_card.html", _ctx(page_title=item.name, item=item, start=start, end=end, by_godown=by_godown,
                                                        tracked=services.tracked(item), avg=services.average_cost(item),
                                                        batches=[b for b in services.batches() if b["batch"].item_id == item.pk],
                                                        serials=item.serials.all()[:200], **data))


@VIEW
def adjust(request):
    initial = {"item": request.GET.get("item")} if request.GET.get("item") else None
    form = AdjustForm(request.POST or None, initial=initial)
    if request.method == "POST":
        if not request.user.has_perm("stock.adjust_stock"):
            raise PermissionDenied
        if form.is_valid():
            cd = form.cleaned_data
            qty = cd["qty"] if cd["direction"] == "add" else -cd["qty"]
            try:
                services.adjust(cd["item"], qty, reason=cd["reason"], user=request.user, godown=cd["godown"], batch=cd["batch"], date=cd["date"])
                messages.success(request, f"Stock of {cd['item'].name} {'increased' if qty > 0 else 'reduced'} by {abs(qty).normalize():f}.")
                return redirect("stock:item", cd["item"].pk)
            except StockError as error:
                form.add_error(None, str(error))
    recent = Movement.objects.filter(kind=Movement.Kind.ADJUSTMENT).select_related("item", "godown", "created_by").order_by("-created_at")[:30]
    return render(request, "stock/adjust.html", _ctx("adjust", page_title="Stock adjustment", form=form, recent=recent))


@VIEW
def transfer(request):
    form = TransferForm(request.POST or None)
    if request.method == "POST":
        if not request.user.has_perm("stock.adjust_stock"):
            raise PermissionDenied
        if form.is_valid():
            cd = form.cleaned_data
            try:
                services.transfer(cd["item"], cd["qty"], from_godown=cd["from_godown"], to_godown=cd["to_godown"], user=request.user, note=cd["note"])
                messages.success(request, f"Moved {cd['qty'].normalize():f} {cd['item'].unit} of {cd['item'].name} to {cd['to_godown'].name}.")
                return redirect("stock:transfer")
            except StockError as error:
                form.add_error(None, str(error))
    recent = (Movement.objects.filter(kind=Movement.Kind.TRANSFER, qty__gt=0).select_related("item", "godown").order_by("-created_at")[:30])
    return render(request, "stock/transfer.html", _ctx("transfer", page_title="Godown transfer", form=form, recent=recent,
                                                      godown_count=Godown.objects.filter(is_deleted=False).count()))


@VIEW
def godowns(request):
    form = GodownForm(request.POST or None)
    if request.method == "POST":
        if not request.user.has_perm("stock.add_godown"):
            raise PermissionDenied
        if request.POST.get("default"):
            godown = get_object_or_404(Godown, pk=request.POST["default"])
            with transaction.atomic():
                Godown.objects.filter(is_default=True).update(is_default=False)
                Godown.objects.filter(pk=godown.pk).update(is_default=True)
            messages.success(request, f"{godown.name} is now the default godown for bills and invoices.")
            return redirect("stock:godowns")
        if form.is_valid():
            godown = form.save(commit=False)
            godown.created_by = request.user
            godown.is_default = not Godown.objects.filter(is_default=True).exists()
            godown.save()
            messages.success(request, f"Godown “{godown.name}” added.")
            return redirect("stock:godowns")
    services.default_godown()
    rows = []
    for g in Godown.objects.filter(is_deleted=False):
        value = sum((r["value"] for r in services.summary(godown=g)), Decimal("0"))
        rows.append((g, value))
    return render(request, "stock/godowns.html", _ctx("godowns", page_title="Godowns", form=form, rows=rows))


@VIEW
def batches(request):
    window = request.GET.get("expiring")
    rows = services.batches(expiring_within=int(window) if window and window.isdigit() else None)
    return render(request, "stock/batches.html", _ctx("batches", page_title="Batches and expiry", rows=rows, window=window or "",
                                                     today=timezone.localdate()))


@VIEW
def batch_edit(request, pk):
    batch = get_object_or_404(Batch, pk=pk)
    form = BatchForm(request.POST or None, instance=batch)
    if request.method == "POST":
        if not request.user.has_perm("stock.change_batch"):
            raise PermissionDenied
        if form.is_valid():
            b = form.save(commit=False)
            b.updated_by = request.user
            b.save()
            messages.success(request, f"Batch {b.number} saved.")
            return redirect("stock:item", batch.item_id)
    return render(request, "stock/batch_form.html", _ctx("batches", page_title=f"Batch {batch.number}", form=form, batch=batch,
                                                        qty=services.on_hand(batch.item, batch=batch)))


@VIEW
def serials(request):
    form = SerialsForm(request.POST or None)
    if request.method == "POST":
        if not request.user.has_perm("stock.add_serialnumber"):
            raise PermissionDenied
        if request.POST.get("serial"):
            from apps.billing.models import Document
            serial = get_object_or_404(SerialNumber, pk=request.POST["serial"])
            doc = None
            if request.POST.get("invoice"):
                doc = Document.objects.filter(doc_type=Document.Type.INVOICE, number__iexact=request.POST["invoice"].strip()).exclude(
                    status__in=[Document.Status.DRAFT, Document.Status.CANCELLED]).first()
                if doc is None:
                    messages.error(request, "No issued invoice with that number.")
                    return redirect("stock:serials")
            try:
                services.set_serial_status(serial, request.POST.get("status", ""), user=request.user, document=doc, note=request.POST.get("note", ""))
                messages.success(request, f"Serial {serial.serial} updated.")
            except StockError as error:
                messages.error(request, str(error))
            return redirect("stock:serials")
        if form.is_valid():
            try:
                added, skipped = services.add_serials(form.cleaned_data["item"], form.cleaned_data["serials"].splitlines(), user=request.user)
                messages.success(request, f"{len(added)} serial number(s) added." + (f" Already there: {', '.join(skipped[:10])}." if skipped else ""))
                return redirect("stock:serials")
            except StockError as error:
                form.add_error(None, str(error))
    status = request.GET.get("status", "in_stock")
    q = request.GET.get("q", "").strip()
    qs = SerialNumber.objects.select_related("item", "document", "godown")
    if status != "all":
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(serial__icontains=q) | qs.filter(item__name__icontains=q)
    return render(request, "stock/serials.html", _ctx("serials", page_title="Serial numbers", form=form, rows=qs[:300], status=status, q=q,
                                                     statuses=SerialNumber.Status.choices))


@VIEW
def openings(request):
    if request.method == "POST":
        if not request.user.has_perm("stock.adjust_stock"):
            raise PermissionDenied
        date = _date(request.POST.get("date"), timezone.localdate())
        ids = request.POST.getlist("item")
        done = 0
        for item in services.tracked_items().filter(pk__in=ids):
            try:
                services.post_opening(item, user=request.user, date=date)
                done += 1
            except StockError as error:
                messages.error(request, str(error))
        messages.success(request, f"Opening stock posted for {done} item(s).")
        return redirect("stock:openings")
    rows = [(i, services.opening_posted(i)) for i in services.tracked_items().order_by("name")]
    from apps.ledger.models import FinancialYear
    return render(request, "stock/openings.html", _ctx("openings", page_title="Opening stock", rows=rows,
                                                      start=FinancialYear.bounds(timezone.localdate())[0]))


@VIEW
def labels(request):
    ids = request.GET.getlist("item")
    try:
        copies = max(1, min(int(request.GET.get("copies", "1")), 100))
    except ValueError:
        copies = 1
    chosen = []
    for item in Item.objects.filter(pk__in=ids, is_deleted=False).order_by("name"):
        code = item.barcode or item.sku
        try:
            chosen.append({"item": item, "code": code, "svg": barcode.svg(code)})
        except ValueError:
            messages.error(request, f"“{code}” cannot be printed as a barcode (letters, digits and symbols only).")
    labels = [c for c in chosen for _ in range(copies)]
    return render(request, "stock/labels.html", _ctx("labels", page_title="Barcode labels", items=Item.objects.filter(is_deleted=False, is_active=True)
                                                    .exclude(item_type=Item.ItemType.LAB_TEST).order_by("name"),
                                                    labels=labels, ids=ids, copies=copies, size=request.GET.get("size", "50x25")))


@VIEW
def barcode_svg(request, pk):
    item = get_object_or_404(Item, pk=pk)
    try:
        return HttpResponse(barcode.svg(item.barcode or item.sku), content_type="image/svg+xml")
    except ValueError:
        return HttpResponse(status=404)


@permission_required("items.view_item", raise_exception=True)
def lookup(request):
    """Barcode / SKU / name search for the POS screen and scanners. JSON."""
    code = request.GET.get("code", "").strip()
    q = request.GET.get("q", "").strip()
    items = []
    exact = services.find_item(code) if code else None
    if exact:
        items = [exact]
    elif q:
        items = list(Item.objects.filter(is_deleted=False, is_active=True).exclude(item_type=Item.ItemType.LAB_TEST)
                     .filter(name__icontains=q).order_by("name")[:12])
    return JsonResponse({"items": [{"id": str(i.pk), "sku": i.sku, "name": i.name, "rate": str(i.sale_price), "gst": str(i.tax_rate),
                                    "unit": i.unit, "hsn": i.hsn_sac, "stock": str(services.on_hand(i)) if services.tracked(i) else None}
                                   for i in items]})


# --------------------------------------------------------------------------- POS quick sale

@permission_required("billing.issue_document", raise_exception=True)
def pos(request):
    from apps.billing import services as billing
    from apps.parties.models import Party
    customers = Party.objects.filter(is_deleted=False, is_active=True).exclude(party_type=Party.PartyType.SUPPLIER).order_by("party_name")
    accounts = billing.money_accounts()
    if request.method == "POST":
        if not request.user.has_perm("billing.add_payment"):
            raise PermissionDenied
        try:
            cart = json.loads(request.POST.get("cart") or "[]")
            customer = customers.get(pk=request.POST.get("customer"))
            account = accounts.get(pk=request.POST.get("account"))
            mode = request.POST.get("mode", "cash")
            if mode not in {"cash", "upi", "card", "bank"}:
                raise StockError("Choose how the customer paid.")
            lines = []
            for row in cart[:200]:
                item = Item.objects.get(pk=row["id"], is_deleted=False)
                qty, rate = Decimal(str(row["qty"])), Decimal(str(row["rate"]))
                if qty <= 0 or rate < 0:
                    raise StockError(f"Check the quantity and rate for {item.name}.")
                lines.append(billing.LineData(item.name, qty, rate, item.tax_rate, item=item, sac_hsn=item.hsn_sac, unit=item.unit,
                                              discount_pct=Decimal(str(row.get("disc") or 0))))
            if not lines:
                raise StockError("Add at least one item.")
            with transaction.atomic():
                doc = billing.create_draft(billing.T.INVOICE, customer, user=request.user, lines=lines,
                                           price_includes_tax=request.POST.get("inclusive") == "1", notes="Counter sale")
                doc = billing.issue(doc, request.user)
                paid = None
                if request.POST.get("paid") == "1" and doc.total > 0:
                    paid = billing.record_payment(customer, date=doc.date, mode=mode, account=account, amount=doc.total, allocations=[(doc, doc.total)],
                                                  user=request.user, reference=request.POST.get("reference", "")[:60])
            messages.success(request, f"{doc.number} saved for ₹{doc.total}" + (" and paid." if paid else "."))
            return redirect(f"{request.path}?printed={doc.pk}")
        except (Party.DoesNotExist, Item.DoesNotExist, KeyError, ValueError, InvalidOperation, json.JSONDecodeError) as error:
            messages.error(request, str(error) if isinstance(error, (StockError, billing.BillingError)) else "Something in the bill is not valid. Check and try again.")
        except billing.BillingError as error:
            messages.error(request, str(error))
        return redirect("stock:pos")
    printed = request.GET.get("printed")
    return render(request, "stock/pos.html", _ctx("pos", page_title="Quick sale (POS)", customers=customers, accounts=accounts, printed=printed))


@permission_required("billing.view_document", raise_exception=True)
def thermal(request, pk):
    """58 mm / 80 mm roll-printer receipt for an issued invoice. Opens the print dialog by itself."""
    from apps.billing.models import Document
    from apps.core.models import CompanyProfile
    doc = get_object_or_404(Document.objects.prefetch_related("lines"), pk=pk)
    width = "58" if request.GET.get("w") == "58" else "80"
    return render(request, "stock/thermal.html", {"doc": doc, "company": CompanyProfile.get(), "width": width,
                                                  "tax": doc.cgst + doc.sgst + doc.igst})
