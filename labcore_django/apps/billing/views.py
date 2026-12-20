"""SparkVy Billing screens (admin host). Business rules live in services.py."""
import json
from decimal import Decimal

from apps.notify.providers.registry import is_live

from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db.models import Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import ListView

from apps.core import audit
from apps.core.exports import ExcelExportMixin
from apps.core.models import AuditLog, CompanyProfile
from apps.intake.models import SampleRequest
from apps.items.models import Item
from apps.ledger import services as ledger
from apps.ledger.models import Account, FinancialYear
from apps.parties.models import Party

from . import pdf, services
from .forms import ApplyAdvanceForm, BankAccountForm, CancelForm, DocumentForm, LineFormSet, PaymentForm
from .models import Document, Payment
from .services import BillingError

T, S = Document.Type, Document.Status
TYPE_SLUGS = {"quotations": T.QUOTATION, "proformas": T.PROFORMA, "sale-orders": T.SALE_ORDER, "challans": T.DELIVERY_CHALLAN,
              "invoices": T.INVOICE, "credit-notes": T.CREDIT_NOTE}
SLUG_OF = {v: k for k, v in TYPE_SLUGS.items()}
ZERO = Decimal("0.00")


def _type_or_404(slug):
    if slug not in TYPE_SLUGS:
        raise Http404
    return TYPE_SLUGS[slug]


def _ctx(request, **extra):
    """Shared page context. Receipt pages mark "Receipts" as the open menu item (not "Billing")."""
    match = getattr(request, "resolver_match", None)
    menu = {"tab": "payments"} if match and (match.url_name or "").startswith("payment") else {}
    return {"active_module": "billing", "doc_types": [(slug, Document.Type(t).label) for slug, t in TYPE_SLUGS.items()], **menu, **extra}


# --------------------------------------------------------------------------- dashboard

@permission_required("billing.view_document", raise_exception=True)
def dashboard(request):
    today = timezone.localdate()
    month_start = today.replace(day=1)
    invoices = Document.objects.filter(doc_type=T.INVOICE).exclude(status__in=[S.DRAFT, S.CANCELLED])
    credit = Document.objects.filter(doc_type=T.CREDIT_NOTE).exclude(status__in=[S.DRAFT, S.CANCELLED])
    receipts = Payment.objects.filter(status=Payment.Status.POSTED)

    def total(qs, field="total"):
        return qs.aggregate(s=Sum(field))["s"] or ZERO

    open_invoices = invoices.filter(status__in=[S.ISSUED, S.PARTLY_PAID])
    debtors = (open_invoices.values("customer_id", "party_name").annotate(due=Sum("balance_due")).order_by("-due")[:8])
    to_verify = (SampleRequest.objects.exclude(payment_reference="", payment_slip__isnull=True)
                 .filter(payments__isnull=True).order_by("-submitted_at")[:10])
    cards = {
        "billed_today": total(invoices.filter(date=today)) - total(credit.filter(date=today)),
        "billed_month": total(invoices.filter(date__gte=month_start)) - total(credit.filter(date__gte=month_start)),
        "received_today": total(receipts.filter(date=today), "amount"),
        "received_month": total(receipts.filter(date__gte=month_start), "amount"),
        "outstanding": total(open_invoices, "balance_due"),
        "overdue": total(open_invoices.filter(due_date__lt=today), "balance_due"),
    }
    balances = [(a, ledger.account_balance(a)) for a in services.money_accounts()]
    return render(request, "billing/dashboard.html", _ctx(
        request, page_title="Billing", cards=cards, debtors=debtors, to_verify=to_verify, balances=balances,
        drafts=Document.objects.filter(status=S.DRAFT).order_by("-updated_at")[:8],
        recent=invoices.order_by("-date", "-number")[:8],
    ))


# --------------------------------------------------------------------------- lists

class DocumentListView(PermissionRequiredMixin, ExcelExportMixin, ListView):
    permission_required = "billing.view_document"
    template_name = "billing/document_list.html"
    context_object_name = "documents"
    paginate_by = 30
    export_headers = ["Number", "Date", "Customer", "GSTIN", "Place of supply", "Taxable", "CGST", "SGST", "IGST", "Round off", "Total", "Balance due", "Status"]

    def dispatch(self, request, *args, **kwargs):
        self.doc_type = _type_or_404(kwargs["slug"])
        self.export_filename = kwargs["slug"]
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        qs = Document.objects.filter(doc_type=self.doc_type).order_by("-date", "-created_at")
        g = self.request.GET
        if g.get("q", "").strip():
            q = g["q"].strip()
            qs = qs.filter(Q(number__icontains=q) | Q(party_name__icontains=q) | Q(party_gstin__icontains=q) | Q(customer_reference__icontains=q))
        if g.get("status"):
            qs = qs.filter(status=g["status"])
        if g.get("from"):
            qs = qs.filter(date__gte=g["from"])
        if g.get("to"):
            qs = qs.filter(date__lte=g["to"])
        if g.get("overdue"):
            qs = qs.filter(status__in=[S.ISSUED, S.PARTLY_PAID], due_date__lt=timezone.localdate())
        return qs

    def export_rows(self, queryset):
        for d in queryset:
            yield [d.number or "draft", d.date, d.party_name, d.party_gstin, d.place_of_supply, d.taxable, d.cgst, d.sgst, d.igst,
                   d.round_off, d.total, d.balance_due, d.get_status_display()]

    def get_context_data(self, **kwargs):
        data = super().get_context_data(**kwargs)
        totals = self.get_queryset().exclude(status__in=[S.DRAFT, S.CANCELLED]).aggregate(t=Sum("total"), b=Sum("balance_due"))
        return {**data, **_ctx(self.request, page_title=Document.Type(self.doc_type).label + "s", doc_type=self.doc_type,
                               slug=self.kwargs["slug"], statuses=S.choices, totals=totals, today=timezone.localdate())}


# --------------------------------------------------------------------------- editor

def script_json(data) -> str:
    """JSON that is safe inside <script type="application/json">: <, > and & are escaped."""
    return json.dumps(data).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _item_data():
    return {str(i.pk): {"name": i.name, "sac": i.hsn_sac, "industry": str(i.sale_price),
                        "academy": str(i.academy_price if i.academy_price is not None else i.sale_price),
                        "purchase": str(i.purchase_price),
                        "gst": str(i.tax_rate.normalize() if i.tax_rate == i.tax_rate.to_integral() else i.tax_rate),
                        "unit": "test" if i.item_type == Item.ItemType.LAB_TEST else i.unit}
            for i in Item.objects.filter(is_deleted=False, is_active=True)}


def _party_data():
    return {str(p.pk): {"category": p.customer_category, "state": p.state_code, "gstin": p.gst_number if p.gst_registered else ""}
            for p in Party.objects.filter(is_deleted=False, is_active=True)}


def _lines_from_formset(formset):
    lines = []
    for form in formset:
        if not form.cleaned_data or form.cleaned_data.get("DELETE"):
            continue
        cd = form.cleaned_data
        job = None
        if cd.get("test_job"):
            from apps.lab.models import TestJob
            job = TestJob.objects.filter(pk=cd["test_job"]).first()
        lines.append(services.LineData(
            description=cd["description"], qty=cd["qty"], rate=cd["rate"], gst_rate=cd["gst_rate"], item=cd.get("item"),
            test_job=job, sac_hsn=cd.get("sac_hsn", ""), unit=cd.get("unit") or "nos", discount_pct=cd.get("discount_pct") or ZERO,
        ))
    return lines


def _render_editor(request, doc_type, form, formset, doc=None):
    company = CompanyProfile.get()
    return render(request, "billing/document_form.html", _ctx(
        request, page_title=(f"Edit {doc}" if doc else f"New {Document.Type(doc_type).label.lower()}"), doc=doc, doc_type=doc_type,
        type_label=Document.Type(doc_type).label, form=form, formset=formset, slug=SLUG_OF[doc_type],
        item_json=script_json(_item_data()), party_json=script_json(_party_data()), company_state=company.state_code,
        charges_gst=company.charges_gst,
    ))


@permission_required("billing.add_document", raise_exception=True)
def document_new(request, slug):
    doc_type = _type_or_404(slug)
    if doc_type == T.CREDIT_NOTE:
        messages.info(request, "Raise a credit note from the invoice it corrects.")
        return redirect("billing:list", slug="invoices")
    today = timezone.localdate()
    initial = {"date": today, "terms": CompanyProfile.get().default_terms}
    if request.GET.get("customer"):
        initial["customer"] = request.GET["customer"]
    form = DocumentForm(request.POST or None, doc_type=doc_type, initial=initial)
    formset = LineFormSet(request.POST or None, prefix="lines", initial=None if request.POST else [{"qty": 1, "gst_rate": "18"}])
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        cd = form.cleaned_data
        try:
            doc = services.create_draft(doc_type, cd["customer"], user=request.user, date=cd["date"], lines=_lines_from_formset(formset),
                                        bill_discount=cd.get("bill_discount") or ZERO, customer_reference=cd["customer_reference"],
                                        notes=cd["notes"], price_includes_tax=cd["price_includes_tax"])
            _apply_header(doc, cd)
            return _after_save(request, doc)
        except BillingError as error:
            form.add_error(None, str(error))
    return _render_editor(request, doc_type, form, formset)


def _apply_header(doc, cd):
    doc.terms = cd.get("terms", doc.terms)
    if cd.get("due_date"):
        doc.due_date = cd["due_date"]
    doc.save(update_fields=["terms", "due_date", "updated_at"])


def _after_save(request, doc):
    if request.POST.get("action") == "issue" and request.user.has_perm("billing.issue_document"):
        try:
            services.issue(doc, request.user)
            messages.success(request, f"{doc.title} {Document.objects.get(pk=doc.pk).number} issued.")
        except BillingError as error:
            messages.error(request, str(error))
    else:
        messages.success(request, "Draft saved.")
    return redirect(doc.get_absolute_url())


@permission_required("billing.change_document", raise_exception=True)
def document_edit(request, pk):
    doc = get_object_or_404(Document, pk=pk)
    if not doc.is_draft:
        messages.error(request, "Issued documents cannot be edited. Cancel it, or raise a credit note.")
        return redirect(doc.get_absolute_url())
    initial = {"customer": doc.customer_id, "date": doc.date, "due_date": doc.due_date, "customer_reference": doc.customer_reference,
               "price_includes_tax": doc.price_includes_tax, "bill_discount": doc.bill_discount or None, "notes": doc.notes, "terms": doc.terms}
    lines = [{"item": l.item_id, "description": l.description, "sac_hsn": l.sac_hsn, "qty": l.qty.normalize(), "unit": l.unit, "rate": l.rate,
              "discount_pct": l.discount_pct or None, "gst_rate": str(l.gst_rate.normalize()), "test_job": str(l.test_job_id or "")}
             for l in doc.lines.all()]
    locked = doc.doc_type == T.CREDIT_NOTE or bool(doc.sample_request_id)
    form = DocumentForm(request.POST or None, doc_type=doc.doc_type, initial=initial, lock_customer=locked)
    formset = LineFormSet(request.POST or None, prefix="lines", initial=None if request.POST else lines)
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        cd = form.cleaned_data
        try:
            if not locked and cd["customer"].pk != doc.customer_id:
                services.snapshot_party(doc, cd["customer"])
            doc.date, doc.customer_reference, doc.notes = cd["date"], cd["customer_reference"], cd["notes"]
            doc.save()
            services.set_lines(doc, _lines_from_formset(formset), bill_discount=cd.get("bill_discount") or ZERO,
                               user=request.user, price_includes_tax=cd["price_includes_tax"])
            _apply_header(doc, cd)
            return _after_save(request, doc)
        except BillingError as error:
            form.add_error(None, str(error))
    return _render_editor(request, doc.doc_type, form, formset, doc)


@permission_required("billing.view_document", raise_exception=True)
def document_detail(request, pk):
    doc = get_object_or_404(Document.objects.select_related("customer", "sample_request", "original_invoice", "converted_from"), pk=pk)
    allocations = doc.allocations.select_related("payment").order_by("date")
    conversions = list(ALLOWED_TARGETS(doc))
    return render(request, "billing/document_detail.html", _ctx(
        request, page_title=str(doc), doc=doc, lines=doc.lines.select_related("test_job"), allocations=allocations,
        credit_notes=doc.credit_notes.exclude(status=S.CANCELLED), conversions=conversions, shares=doc.shares.all()[:10],
        cancel_form=CancelForm(), advance=services.available_advance(doc.customer) if doc.is_open and doc.doc_type == T.INVOICE else ZERO,
        slug=SLUG_OF[doc.doc_type], party_balance=ledger.party_balance(doc.customer),
        print_templates=_template_choices(doc.doc_type),
        stock_short=_stock_short(doc), wa_ready=is_live("whatsapp"), email_ready=is_live("email"),
    ))


def _stock_short(doc):
    if not doc.is_draft or doc.doc_type not in (T.INVOICE, T.DELIVERY_CHALLAN):
        return []
    from apps.stock import services as stock
    return stock.shortfalls(doc)


def ALLOWED_TARGETS(doc):
    if doc.status != S.ISSUED:
        return []
    return [(t, Document.Type(t).label) for t in services.ALLOWED_CONVERSIONS.get(doc.doc_type, ())]


@require_POST
@permission_required("billing.issue_document", raise_exception=True)
def document_issue(request, pk):
    doc = get_object_or_404(Document, pk=pk)
    try:
        doc = services.issue(doc, request.user)
        messages.success(request, f"{doc.title} {doc.number} issued.")
    except BillingError as error:
        messages.error(request, str(error))
    return redirect("billing:doc", pk=pk)


@require_POST
@permission_required("billing.change_document", raise_exception=True)
def document_discard(request, pk):
    doc = get_object_or_404(Document, pk=pk)
    slug = SLUG_OF[doc.doc_type]
    try:
        services.discard_draft(doc, request.user)
        messages.success(request, "Draft discarded.")
    except BillingError as error:
        messages.error(request, str(error))
        return redirect("billing:doc", pk=pk)
    return redirect("billing:list", slug=slug)


@require_POST
@permission_required("billing.cancel_document", raise_exception=True)
def document_cancel(request, pk):
    doc = get_object_or_404(Document, pk=pk)
    form = CancelForm(request.POST)
    try:
        if not form.is_valid():
            raise BillingError("Give a reason for cancelling.")
        services.cancel(doc, form.cleaned_data["reason"], request.user)
        messages.success(request, f"{doc.title} {doc.number} cancelled. The number is kept and the books are reversed.")
    except BillingError as error:
        messages.error(request, str(error))
    return redirect("billing:doc", pk=pk)


@require_POST
@permission_required("billing.issue_document", raise_exception=True)
def document_convert(request, pk, to):
    doc = get_object_or_404(Document, pk=pk)
    try:
        new = services.convert(doc, to, request.user)
        messages.success(request, f"Draft {new.get_doc_type_display().lower()} created from {doc.number}. Check it and issue.")
        return redirect("billing:edit", pk=new.pk)
    except BillingError as error:
        messages.error(request, str(error))
        return redirect("billing:doc", pk=pk)


@permission_required("billing.add_document", raise_exception=True)
def credit_note_new(request, pk):
    invoice = get_object_or_404(Document, pk=pk, doc_type=T.INVOICE)
    try:
        doc = services.credit_note_for(invoice, services.lines_of(invoice), reason=request.GET.get("reason", "Correction"), user=request.user)
    except BillingError as error:
        messages.error(request, str(error))
        return redirect("billing:doc", pk=pk)
    messages.info(request, "Draft credit note created with all invoice lines. Remove or change lines so it covers only what you are crediting, then issue.")
    return redirect("billing:edit", pk=doc.pk)


@require_POST
@permission_required("billing.add_document", raise_exception=True)
def from_request(request, pk):
    sample_request = get_object_or_404(SampleRequest, pk=pk)
    doc_type = request.POST.get("type", T.INVOICE)
    if doc_type not in (T.INVOICE, T.PROFORMA, T.QUOTATION):
        raise Http404
    try:
        doc = services.from_sample_request(sample_request, doc_type, request.user)
    except BillingError as error:
        messages.error(request, str(error))
        return redirect("intake:request_detail", pk=pk)
    messages.success(request, f"Draft {doc.get_doc_type_display().lower()} created with one line per analysis. Check the prices and issue.")
    return redirect("billing:edit", pk=doc.pk)


def _print_template(request, kind):
    """?template=<id> picks another template of this kind for one print; otherwise the default is used."""
    from apps.core.models import DocumentTemplate
    pk = request.GET.get("template")
    return DocumentTemplate.for_kind(kind, pk if pk and pk.isdigit() else None)


def _template_choices(kind):
    from apps.core.models import DocumentTemplate
    return DocumentTemplate.objects.filter(kind=kind)


@permission_required("billing.view_payment", raise_exception=True)
def payment_pdf(request, pk):
    payment = get_object_or_404(Payment.objects.select_related("customer", "sample_request"), pk=pk)
    try:
        data = pdf.receipt_pdf(payment, _print_template(request, "receipt"))
    except pdf.PdfUnavailable as error:
        messages.error(request, str(error))
        return redirect("billing:payment", pk=pk)
    audit.record(AuditLog.Action.FILE_DOWNLOAD, payment, changes={"pdf": "receipt"})
    response = HttpResponse(data, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="Receipt {payment.number.replace("/", "-")}.pdf"'
    return response


@permission_required("billing.view_document", raise_exception=True)
def document_pdf(request, pk):
    doc = get_object_or_404(Document, pk=pk)
    copy = request.GET.get("copy", "original")
    template = _print_template(request, doc.doc_type)
    if request.GET.get("format") == "html":
        return HttpResponse(pdf.document_html(doc, copy, template))
    try:
        data = pdf.document_pdf(doc, copy, template)
    except pdf.PdfUnavailable as error:
        messages.error(request, str(error))
        return redirect("billing:doc", pk=pk)
    audit.record(AuditLog.Action.FILE_DOWNLOAD, doc, changes={"pdf": copy})
    response = HttpResponse(data, content_type="application/pdf")
    name = f"{doc.get_doc_type_display()} {doc.number or 'draft'}".replace("/", "-")
    response["Content-Disposition"] = f'{"attachment" if request.GET.get("download") else "inline"}; filename="{name}.pdf"'
    response["Cache-Control"] = "private, no-store"
    return response


@require_POST
@permission_required("billing.issue_document", raise_exception=True)
def document_share(request, pk):
    from .share import share
    doc = get_object_or_404(Document, pk=pk)
    channels = [c for c in request.POST.getlist("channel") if c in ("whatsapp", "email", "sms")][:1]   # one way at a time
    mobile = request.POST.get("mobile", "").strip() or doc.contact_phone
    email = request.POST.get("email", "").strip() or doc.contact_email
    if not channels:
        messages.error(request, "Choose WhatsApp or Email.")
        return redirect("billing:doc", pk=pk)
    from apps.notify.providers.registry import is_live, not_set_up
    missing, ready = not_set_up(channels), [c for c in channels if is_live(c)]
    if not ready:
        messages.error(request, f"Not sent: {' and '.join(missing)} {'is' if len(missing) == 1 else 'are'} not set up on this system. Download the PDF and send it yourself.")
        return redirect("billing:doc", pk=pk)
    try:
        share(doc, channels=ready, mobile=mobile, email=email, user=request.user)
        messages.success(request, f"Sent by {', '.join(ready)}. See the Message log for delivery." + (f" Not sent by {', '.join(missing)}: not set up." if missing else ""))
    except (ValueError, pdf.PdfUnavailable) as error:
        messages.error(request, str(error))
    return redirect("billing:doc", pk=pk)


# --------------------------------------------------------------------------- payments

class PaymentListView(PermissionRequiredMixin, ExcelExportMixin, ListView):
    permission_required = "billing.view_payment"
    template_name = "billing/payment_list.html"
    context_object_name = "payments"
    paginate_by = 30
    export_filename = "receipts"
    export_headers = ["Number", "Date", "Customer", "Mode", "Reference", "Received", "TDS", "Status"]

    def get_queryset(self):
        qs = Payment.objects.select_related("customer", "account").order_by("-date", "-created_at")
        g = self.request.GET
        if g.get("q", "").strip():
            q = g["q"].strip()
            qs = qs.filter(Q(number__icontains=q) | Q(customer__party_name__icontains=q) | Q(reference__icontains=q))
        if g.get("from"):
            qs = qs.filter(date__gte=g["from"])
        if g.get("to"):
            qs = qs.filter(date__lte=g["to"])
        return qs

    def export_rows(self, queryset):
        for p in queryset:
            yield [p.number, p.date, p.customer.party_name, p.get_mode_display(), p.reference, p.amount, p.tds_amount, p.get_status_display()]

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), **_ctx(self.request, page_title="Receipts")}


@permission_required("billing.add_payment", raise_exception=True)
def payment_new(request):
    sample_request = None
    initial = {"date": timezone.localdate()}
    if request.GET.get("request"):
        if not request.user.has_perm("billing.verify_payment"):
            raise Http404
        sample_request = get_object_or_404(SampleRequest, pk=request.GET["request"])
        initial.update({"customer": sample_request.customer_id, "amount": sample_request.payment_amount,
                        "reference": sample_request.payment_reference, "mode": Payment.Mode.UPI})
    elif request.GET.get("customer"):
        initial["customer"] = request.GET["customer"]
    bank = services.money_accounts().filter(kind=Account.Kind.BANK).first()
    if bank:
        initial["account"] = bank.pk
    form = PaymentForm(request.POST or None, initial=initial, lock_customer=sample_request is not None)
    customer = None
    if form.is_bound and form.is_valid():
        customer = form.cleaned_data["customer"]
    elif initial.get("customer"):
        customer = Party.objects.filter(pk=initial["customer"]).first()
    invoices = list(services.open_invoices(customer)) if customer else []
    for invoice in invoices:
        invoice.alloc_value = request.POST.get(f"alloc-{invoice.pk}", "")
    if request.method == "POST" and form.is_valid():
        allocations = []
        for invoice in invoices:
            raw = request.POST.get(f"alloc-{invoice.pk}", "").strip()
            if raw:
                try:
                    allocations.append((invoice, Decimal(raw)))
                except ArithmeticError:
                    form.add_error(None, f"Enter a number for {invoice.number}.")
        if not form.errors:
            cd = form.cleaned_data
            try:
                payment = services.record_payment(
                    customer, date=cd["date"], mode=cd["mode"], account=cd["account"], amount=cd["amount"], tds_amount=cd.get("tds_amount") or ZERO,
                    reference=cd["reference"], cheque_no=cd["cheque_no"], cheque_date=cd["cheque_date"], notes=cd["notes"],
                    allocations=allocations, user=request.user, sample_request=sample_request,
                    slip=sample_request.payment_slip if sample_request else None,
                )
                messages.success(request, f"Receipt {payment.number} saved." + (" Unallocated money is kept as an advance." if payment.unallocated else ""))
                return redirect(payment.get_absolute_url())
            except BillingError as error:
                form.add_error(None, str(error))
    return render(request, "billing/payment_form.html", _ctx(
        request, page_title="Verify payment" if sample_request else "New receipt", form=form, invoices=invoices,
        sample_request=sample_request, customer=customer, posted=request.POST,
    ))


@permission_required("billing.view_payment", raise_exception=True)
def payment_detail(request, pk):
    payment = get_object_or_404(Payment.objects.select_related("customer", "account", "sample_request"), pk=pk)
    return render(request, "billing/payment_detail.html", _ctx(
        request, page_title=str(payment), payment=payment, allocations=payment.allocations.select_related("document"),
        print_templates=_template_choices("receipt"),
        apply_form=ApplyAdvanceForm(customer=payment.customer), cancel_form=CancelForm(),
    ))


@require_POST
@permission_required("billing.add_payment", raise_exception=True)
def payment_apply(request, pk):
    payment = get_object_or_404(Payment, pk=pk)
    form = ApplyAdvanceForm(request.POST, customer=payment.customer)
    try:
        if not form.is_valid():
            raise BillingError("Choose an invoice and an amount.")
        services.apply_advance(payment, form.cleaned_data["document"], form.cleaned_data["amount"], request.user)
        messages.success(request, "Advance applied.")
    except BillingError as error:
        messages.error(request, str(error))
    return redirect("billing:payment", pk=pk)


@require_POST
@permission_required("billing.change_payment", raise_exception=True)
def payment_cancel(request, pk):
    payment = get_object_or_404(Payment, pk=pk)
    form = CancelForm(request.POST)
    try:
        if not form.is_valid():
            raise BillingError("Give a reason for cancelling.")
        services.cancel_payment(payment, form.cleaned_data["reason"], request.user)
        messages.success(request, f"Receipt {payment.number} cancelled and reversed.")
    except BillingError as error:
        messages.error(request, str(error))
    return redirect("billing:payment", pk=pk)


# --------------------------------------------------------------------------- settings: years and bank accounts

@permission_required("ledger.view_account", raise_exception=True)
def books_settings(request):
    FinancialYear.for_date(timezone.localdate())
    bank_form = BankAccountForm(request.POST if request.POST.get("form") == "bank" else None)
    if request.method == "POST":
        if request.POST.get("form") == "bank" and request.user.has_perm("ledger.add_account"):
            if bank_form.is_valid():
                bank_form.save()
                messages.success(request, "Bank account added.")
                return redirect("billing:books")
        elif request.POST.get("form") == "lock" and request.user.has_perm("ledger.lock_period"):
            fy = get_object_or_404(FinancialYear, pk=request.POST.get("fy"))
            value = request.POST.get("locked_until") or None
            old = fy.locked_until
            if value and not (str(fy.start_date) <= value <= str(fy.end_date)):
                messages.error(request, "The lock date must be inside the financial year.")
            else:
                fy.locked_until, fy.locked_by, fy.locked_at = value, request.user, timezone.now()
                fy.save()
                audit.record(AuditLog.Action.UPDATE, fy, changes={"locked_until": [old, value]})
                messages.success(request, f"{fy}: books locked up to {value}." if value else f"{fy}: unlocked.")
                return redirect("billing:books")
        else:
            raise Http404
    totals = ledger.debit_credit_by_account()
    accounts = []
    for a in Account.objects.filter(is_deleted=False).order_by("code"):
        debit, credit = totals.get(a.pk, (ZERO, ZERO))
        accounts.append((a, debit - credit))
    return render(request, "billing/books.html", _ctx(request, page_title="Books and accounts", years=FinancialYear.objects.all(),
                                                       accounts=accounts, bank_form=bank_form))
