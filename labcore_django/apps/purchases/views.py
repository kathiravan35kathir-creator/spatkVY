"""Purchases screens: bills, returns, Payment-Out. Business rules live in services.py."""
import datetime
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db.models import Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import ListView

from apps.billing.views import _item_data, _party_data, script_json
from apps.core.exports import ExcelExportMixin
from apps.core.models import CompanyProfile
from apps.ledger import services as ledger
from apps.ledger.models import Account
from apps.parties.models import Party

from . import services
from .forms import ApplyAdvanceForm, BillForm, CancelForm, LineFormSet, PaymentForm
from .models import Bill, SupplierPayment
from .services import PurchaseError

T, S = Bill.Type, Bill.Status
SLUGS = {"bills": T.BILL, "returns": T.RETURN}
SLUG_OF = {v: k for k, v in SLUGS.items()}
ZERO = Decimal("0.00")


def _ctx(**extra):
    return {"active_module": "purchases", **extra}


# --------------------------------------------------------------------------- overview

@permission_required("purchases.view_bill", raise_exception=True)
def dashboard(request):
    today = timezone.localdate()
    month_start = today.replace(day=1)
    posted = Bill.objects.exclude(status__in=[S.DRAFT, S.CANCELLED])
    bills, returns = posted.filter(doc_type=T.BILL), posted.filter(doc_type=T.RETURN)
    open_bills = bills.filter(status__in=[S.POSTED, S.PARTLY_PAID])
    paid = SupplierPayment.objects.filter(status=SupplierPayment.Status.POSTED)

    def total(qs, field="total"):
        return qs.aggregate(s=Sum(field))["s"] or ZERO

    itc = services.itc_summary(month_start, today)
    cards = {
        "bought_month": total(bills.filter(date__gte=month_start)) - total(returns.filter(date__gte=month_start)),
        "paid_month": total(paid.filter(date__gte=month_start), "amount"),
        "payable": total(open_bills, "balance_due"),
        "overdue": total(open_bills.filter(due_date__lt=today), "balance_due"),
        "due_week": total(open_bills.filter(due_date__gte=today, due_date__lte=today + datetime.timedelta(days=7)), "balance_due"),
        "itc_month": itc["total"],
    }
    creditors = open_bills.values("supplier_id", "party_name").annotate(due=Sum("balance_due")).order_by("-due")[:8]
    return render(request, "purchases/dashboard.html", _ctx(
        page_title="Purchases", cards=cards, creditors=creditors, itc=itc, today=today,
        due_soon=open_bills.order_by("due_date")[:10], drafts=Bill.objects.filter(status=S.DRAFT).order_by("-updated_at")[:8],
    ))


# --------------------------------------------------------------------------- lists

class BillListView(PermissionRequiredMixin, ExcelExportMixin, ListView):
    permission_required = "purchases.view_bill"
    template_name = "purchases/bill_list.html"
    context_object_name = "bills"
    paginate_by = 30
    export_headers = ["Our no.", "Supplier bill no.", "Date", "Supplier", "GSTIN", "Taxable", "CGST", "SGST", "IGST",
                      "Reverse charge", "ITC", "Total", "Balance", "Status"]

    def dispatch(self, request, *args, **kwargs):
        if kwargs["slug"] not in SLUGS:
            raise Http404
        self.doc_type = SLUGS[kwargs["slug"]]
        self.export_filename = f"purchase-{kwargs['slug']}"
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        qs = Bill.objects.filter(doc_type=self.doc_type).order_by("-date", "-created_at")
        g = self.request.GET
        if g.get("q", "").strip():
            q = g["q"].strip()
            qs = qs.filter(Q(number__icontains=q) | Q(supplier_invoice_no__icontains=q) | Q(party_name__icontains=q) | Q(party_gstin__icontains=q))
        if g.get("status"):
            qs = qs.filter(status=g["status"])
        if g.get("from"):
            qs = qs.filter(date__gte=g["from"])
        if g.get("to"):
            qs = qs.filter(date__lte=g["to"])
        if g.get("overdue"):
            qs = qs.filter(status__in=[S.POSTED, S.PARTLY_PAID], due_date__lt=timezone.localdate())
        return qs

    def export_rows(self, queryset):
        for b in queryset:
            yield [b.number or "draft", b.supplier_invoice_no, b.date, b.party_name, b.party_gstin, b.taxable, b.cgst, b.sgst, b.igst,
                   "Yes" if b.reverse_charge else "No", b.itc, b.total, b.balance_due, b.get_status_display()]

    def get_context_data(self, **kwargs):
        data = super().get_context_data(**kwargs)
        totals = self.get_queryset().exclude(status__in=[S.DRAFT, S.CANCELLED]).aggregate(t=Sum("total"), b=Sum("balance_due"))
        return {**data, **_ctx(page_title=Bill.Type(self.doc_type).label + "s", doc_type=self.doc_type, slug=self.kwargs["slug"],
                               statuses=S.choices, totals=totals, today=timezone.localdate())}


# --------------------------------------------------------------------------- editor

def _lines(formset):
    lines = []
    for form in formset:
        cd = form.cleaned_data
        if not cd or cd.get("DELETE"):
            continue
        lines.append(services.LineData(description=cd["description"], qty=cd["qty"], rate=cd["rate"], gst_rate=cd["gst_rate"],
                                       item=cd.get("item"), sac_hsn=cd.get("sac_hsn", ""), unit=cd.get("unit") or "nos",
                                       discount_pct=cd.get("discount_pct") or ZERO))
    return lines


def _editor(request, doc_type, form, formset, bill=None):
    company = CompanyProfile.get()
    label = Bill.Type(doc_type).label
    return render(request, "purchases/bill_form.html", _ctx(
        page_title=f"Edit draft {label.lower()}" if bill else f"New {label.lower()}", bill=bill, doc_type=doc_type,
        type_label=label, form=form, formset=formset, slug=SLUG_OF[doc_type], item_json=script_json(_item_data()),
        party_json=script_json(_party_data()), company_state=company.state_code, charges_gst=True,
    ))


def _after_save(request, bill):
    if request.POST.get("action") == "post" and request.user.has_perm("purchases.post_bill"):
        try:
            bill = services.post(bill, request.user)
            messages.success(request, f"{bill.get_doc_type_display()} {bill.number} posted to the books.")
        except PurchaseError as error:
            messages.error(request, str(error))
    else:
        messages.success(request, "Draft saved.")
    return redirect("purchases:bill", pk=bill.pk)


@permission_required("purchases.add_bill", raise_exception=True)
def bill_new(request):
    initial = {"date": timezone.localdate(), "itc_eligible": True}
    if request.GET.get("supplier"):
        initial["supplier"] = request.GET["supplier"]
    form = BillForm(request.POST or None, initial=initial)
    formset = LineFormSet(request.POST or None, prefix="lines", initial=None if request.POST else [{"qty": 1, "gst_rate": "18"}])
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        cd = form.cleaned_data
        try:
            bill = services.create_draft(
                cd["supplier"], user=request.user, date=cd["date"], lines=_lines(formset), bill_discount=cd.get("bill_discount") or ZERO,
                supplier_invoice_no=cd["supplier_invoice_no"], due_date=cd.get("due_date"), notes=cd["notes"],
                price_includes_tax=cd["price_includes_tax"], reverse_charge=cd["reverse_charge"], itc_eligible=cd["itc_eligible"])
            return _after_save(request, bill)
        except PurchaseError as error:
            form.add_error(None, str(error))
    return _editor(request, T.BILL, form, formset)


@permission_required("purchases.change_bill", raise_exception=True)
def bill_edit(request, pk):
    bill = get_object_or_404(Bill, pk=pk)
    if not bill.is_draft:
        messages.error(request, "Posted bills cannot be edited. Cancel it, or record a purchase return.")
        return redirect("purchases:bill", pk=pk)
    initial = {"supplier": bill.supplier_id, "supplier_invoice_no": bill.supplier_invoice_no, "date": bill.date, "due_date": bill.due_date,
               "price_includes_tax": bill.price_includes_tax, "reverse_charge": bill.reverse_charge, "itc_eligible": bill.itc_eligible,
               "bill_discount": bill.bill_discount or None, "notes": bill.notes, "reason": bill.reason}
    lines = [{"item": l.item_id, "description": l.description, "sac_hsn": l.sac_hsn, "qty": l.qty.normalize(), "unit": l.unit,
              "rate": l.rate, "discount_pct": l.discount_pct or None, "gst_rate": str(l.gst_rate.normalize())} for l in bill.lines.all()]
    is_return = bill.doc_type == T.RETURN
    form = BillForm(request.POST or None, doc_type=bill.doc_type, initial=initial, lock_supplier=is_return)
    formset = LineFormSet(request.POST or None, prefix="lines", initial=None if request.POST else lines)
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        cd = form.cleaned_data
        try:
            bill.date, bill.notes = cd["date"], cd["notes"]
            if is_return:
                bill.reason = cd.get("reason", "")[:200]
            else:
                bill.supplier_invoice_no = cd["supplier_invoice_no"].strip()
                bill.due_date = cd.get("due_date") or bill.due_date
                bill.price_includes_tax, bill.reverse_charge, bill.itc_eligible = cd["price_includes_tax"], cd["reverse_charge"], cd["itc_eligible"]
                services.snapshot_supplier(bill, cd["supplier"])
            bill.save()
            services.set_lines(bill, _lines(formset), bill_discount=cd.get("bill_discount") or ZERO, user=request.user)
            return _after_save(request, bill)
        except PurchaseError as error:
            form.add_error(None, str(error))
    return _editor(request, bill.doc_type, form, formset, bill)


@permission_required("purchases.view_bill", raise_exception=True)
def bill_detail(request, pk):
    bill = get_object_or_404(Bill.objects.select_related("supplier", "original_bill", "voucher"), pk=pk)
    entries = bill.voucher.entries.select_related("account") if bill.voucher_id else []
    return render(request, "purchases/bill_detail.html", _ctx(
        page_title=str(bill), bill=bill, lines=bill.lines.all(), slug=SLUG_OF[bill.doc_type], entries=entries,
        allocations=bill.allocations.select_related("payment").order_by("date"), returns=bill.returns.exclude(status=S.CANCELLED),
        cancel_form=CancelForm(), advance=services.supplier_advance(bill.supplier) if bill.is_open else ZERO,
        supplier_balance=services.supplier_balance(bill.supplier),
    ))


@require_POST
@permission_required("purchases.post_bill", raise_exception=True)
def bill_post(request, pk):
    bill = get_object_or_404(Bill, pk=pk)
    try:
        bill = services.post(bill, request.user)
        messages.success(request, f"{bill.get_doc_type_display()} {bill.number} posted to the books.")
    except PurchaseError as error:
        messages.error(request, str(error))
    return redirect("purchases:bill", pk=pk)


@require_POST
@permission_required("purchases.change_bill", raise_exception=True)
def bill_discard(request, pk):
    bill = get_object_or_404(Bill, pk=pk)
    slug = SLUG_OF[bill.doc_type]
    try:
        services.discard_draft(bill, request.user)
        messages.success(request, "Draft discarded.")
    except PurchaseError as error:
        messages.error(request, str(error))
        return redirect("purchases:bill", pk=pk)
    return redirect("purchases:list", slug=slug)


@require_POST
@permission_required("purchases.cancel_bill", raise_exception=True)
def bill_cancel(request, pk):
    bill = get_object_or_404(Bill, pk=pk)
    form = CancelForm(request.POST)
    try:
        if not form.is_valid():
            raise PurchaseError("Give a reason for cancelling.")
        services.cancel(bill, form.cleaned_data["reason"], request.user)
        messages.success(request, f"{bill.get_doc_type_display()} {bill.number} cancelled. The number is kept and the books are reversed.")
    except PurchaseError as error:
        messages.error(request, str(error))
    return redirect("purchases:bill", pk=pk)


@require_POST
@permission_required("purchases.add_bill", raise_exception=True)
def bill_return(request, pk):
    bill = get_object_or_404(Bill, pk=pk, doc_type=T.BILL)
    try:
        ret = services.return_for(bill, user=request.user)
    except PurchaseError as error:
        messages.error(request, str(error))
        return redirect("purchases:bill", pk=pk)
    messages.info(request, "Draft return created with all bill lines. Keep only what you are sending back, then post.")
    return redirect("purchases:edit", pk=ret.pk)


# --------------------------------------------------------------------------- Payment-Out

class PaymentListView(PermissionRequiredMixin, ExcelExportMixin, ListView):
    permission_required = "purchases.view_supplierpayment"
    template_name = "purchases/payment_list.html"
    context_object_name = "payments"
    paginate_by = 30
    export_filename = "payments-out"
    export_headers = ["Number", "Date", "Supplier", "Mode", "Reference", "Paid", "TDS", "Status"]

    def get_queryset(self):
        qs = SupplierPayment.objects.select_related("supplier", "account").order_by("-date", "-created_at")
        g = self.request.GET
        if g.get("q", "").strip():
            q = g["q"].strip()
            qs = qs.filter(Q(number__icontains=q) | Q(supplier__party_name__icontains=q) | Q(reference__icontains=q))
        if g.get("from"):
            qs = qs.filter(date__gte=g["from"])
        if g.get("to"):
            qs = qs.filter(date__lte=g["to"])
        return qs

    def export_rows(self, queryset):
        for p in queryset:
            yield [p.number, p.date, p.supplier.party_name, p.get_mode_display(), p.reference, p.amount, p.tds_amount, p.get_status_display()]

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), **_ctx(page_title="Payments out", tab="payments")}


@permission_required("purchases.add_supplierpayment", raise_exception=True)
def payment_new(request):
    initial = {"date": timezone.localdate()}
    if request.GET.get("supplier"):
        initial["supplier"] = request.GET["supplier"]
    bank = services.money_accounts().filter(kind=Account.Kind.BANK).first()
    if bank:
        initial["account"] = bank.pk
    form = PaymentForm(request.POST or None, initial=initial)
    supplier = None
    if form.is_bound and form.is_valid():
        supplier = form.cleaned_data["supplier"]
    elif initial.get("supplier"):
        supplier = Party.objects.filter(pk=initial["supplier"]).first()
    bills = list(services.open_bills(supplier)) if supplier else []
    for bill in bills:
        bill.alloc_value = request.POST.get(f"alloc-{bill.pk}", "")
    if request.method == "POST" and form.is_valid():
        allocations = []
        for bill in bills:
            raw = request.POST.get(f"alloc-{bill.pk}", "").strip()
            if raw:
                try:
                    allocations.append((bill, Decimal(raw)))
                except (ArithmeticError, InvalidOperation):
                    form.add_error(None, f"Enter a number for {bill.number}.")
        if not form.errors:
            cd = form.cleaned_data
            try:
                payment = services.record_payment(
                    supplier, date=cd["date"], mode=cd["mode"], account=cd["account"], amount=cd["amount"],
                    tds_amount=cd.get("tds_amount") or ZERO, reference=cd["reference"], cheque_no=cd["cheque_no"],
                    cheque_date=cd["cheque_date"], notes=cd["notes"], allocations=allocations, user=request.user)
                messages.success(request, f"Payment {payment.number} saved." + (" Unallocated money is kept as an advance to the supplier." if payment.unallocated else ""))
                return redirect(payment.get_absolute_url())
            except PurchaseError as error:
                form.add_error(None, str(error))
    return render(request, "purchases/payment_form.html", _ctx(page_title="New payment out", form=form, bills=bills, supplier=supplier, tab="payments"))


@permission_required("purchases.view_supplierpayment", raise_exception=True)
def payment_detail(request, pk):
    payment = get_object_or_404(SupplierPayment.objects.select_related("supplier", "account"), pk=pk)
    return render(request, "purchases/payment_detail.html", _ctx(
        page_title=str(payment), payment=payment, allocations=payment.allocations.select_related("bill"), tab="payments",
        apply_form=ApplyAdvanceForm(supplier=payment.supplier), cancel_form=CancelForm(),
    ))


@require_POST
@permission_required("purchases.add_supplierpayment", raise_exception=True)
def payment_apply(request, pk):
    payment = get_object_or_404(SupplierPayment, pk=pk)
    form = ApplyAdvanceForm(request.POST, supplier=payment.supplier)
    try:
        if not form.is_valid():
            raise PurchaseError("Choose a bill and an amount.")
        services.apply_advance(payment, form.cleaned_data["bill"], form.cleaned_data["amount"], request.user)
        messages.success(request, "Advance applied.")
    except PurchaseError as error:
        messages.error(request, str(error))
    return redirect("purchases:payment", pk=pk)


@require_POST
@permission_required("purchases.change_supplierpayment", raise_exception=True)
def payment_cancel(request, pk):
    payment = get_object_or_404(SupplierPayment, pk=pk)
    form = CancelForm(request.POST)
    try:
        if not form.is_valid():
            raise PurchaseError("Give a reason for cancelling.")
        services.cancel_payment(payment, form.cleaned_data["reason"], request.user)
        messages.success(request, f"Payment {payment.number} cancelled and reversed.")
    except PurchaseError as error:
        messages.error(request, str(error))
    return redirect("purchases:payment", pk=pk)


@permission_required("purchases.view_bill", raise_exception=True)
def supplier_statement(request, pk):
    supplier = get_object_or_404(Party, pk=pk)
    creditors = ledger.system_account(Account.Kind.CREDITORS)
    advances = ledger.system_account(Account.Kind.SUPPLIER_ADVANCES)
    from apps.ledger.models import Entry
    entries = (Entry.objects.filter(party=supplier, account__in=[creditors, advances])
               .select_related("voucher", "account").order_by("voucher__date", "voucher__created_at", "position"))
    rows, running = [], ZERO
    for e in entries:
        # Positive running balance = we owe the supplier.
        running += e.credit - e.debit
        rows.append((e, running))
    return render(request, "purchases/statement.html", _ctx(page_title=f"Supplier statement: {supplier.party_name}",
                                                             supplier=supplier, rows=rows, balance=running))
