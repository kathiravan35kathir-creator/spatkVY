"""Automation and data tools: reminders, recurring invoices, Excel import, Tally export."""
import datetime

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.billing.models import Document
from apps.core import audit
from apps.core.models import AuditLog, CompanyProfile
from apps.ledger.models import FinancialYear, Voucher
from apps.notify.providers.registry import is_live

from . import dataio, services
from .models import RecurringInvoice

SESSION_KEY = "tools_import_{}"
IMPORT_PERMS = {"parties": "parties.add_party", "items": "items.add_item"}


def _ctx(**extra):
    return {"active_module": "tools", **extra}


@permission_required("billing.view_document", raise_exception=True)
def index(request):
    today = timezone.localdate()
    overdue = [(d, services.last_reminder(d)) for d in services.overdue(today)[:100]]
    fy_start = FinancialYear.bounds(today)[0]
    return render(request, "tools/index.html", _ctx(
        page_title="Automation and data", overdue=overdue, recurring=RecurringInvoice.objects.filter(is_deleted=False).select_related("customer", "last_document"),
        kinds=list(dataio.KINDS.items()), today=today, fy_start=fy_start, gap=services.REMINDER_GAP_DAYS,
        auto_reminders=settings.AUTO_REMINDERS, messaging_ready=is_live("whatsapp") or is_live("email")))


@require_POST
@permission_required("tools.run_automation", raise_exception=True)
def reminders_run(request):
    only = None
    if request.POST.get("doc"):
        only = list(Document.objects.filter(pk=request.POST["doc"]))
    from apps.notify.providers.registry import not_set_up
    if len(not_set_up(["whatsapp", "email"])) == 2:
        messages.error(request, "No reminders sent: WhatsApp and email are not set up on this system.")
        return redirect("tools:index")
    sent, skipped = services.send_reminders(only=only)
    messages.success(request, f"{len(sent)} reminder(s) sent." + (f" {len(skipped)} skipped (reminded in the last {services.REMINDER_GAP_DAYS} days, or no phone/email)." if skipped else ""))
    return redirect("tools:index")


class RecurringForm(forms.Form):
    name = forms.CharField(max_length=120)
    every_months = forms.TypedChoiceField(label="Repeat every", coerce=int, choices=[(1, "Month"), (2, "2 months"), (3, "3 months (quarterly)"),
                                                                                    (6, "6 months"), (12, "Year")])
    start = forms.DateField(label="First new invoice on", widget=forms.DateInput(attrs={"type": "date"}))
    end_date = forms.DateField(label="Stop after (optional)", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    auto_issue = forms.BooleanField(label="Issue automatically (otherwise a draft is made for you to check)", required=False)


@permission_required("tools.add_recurringinvoice", raise_exception=True)
def recurring_new(request, doc):
    source = get_object_or_404(Document, pk=doc, doc_type=Document.Type.INVOICE)
    form = RecurringForm(request.POST or None, initial={"name": f"{source.party_name} – monthly", "every_months": 1,
                                                        "start": services.add_months(source.date, 1)})
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        try:
            row = services.schedule_from(source, name=cd["name"], every_months=cd["every_months"], start=cd["start"], end_date=cd["end_date"],
                                         auto_issue=cd["auto_issue"], user=request.user)
            messages.success(request, f"“{row.name}” set up. The first invoice is made on {row.next_date:%d/%m/%Y}.")
            return redirect("tools:index")
        except ValueError as error:
            form.add_error(None, str(error))
    return render(request, "tools/recurring_form.html", _ctx(page_title="Repeat this invoice", form=form, source=source))


@require_POST
@permission_required("tools.change_recurringinvoice", raise_exception=True)
def recurring_toggle(request, pk):
    row = get_object_or_404(RecurringInvoice, pk=pk)
    row.is_paused, row.updated_by = not row.is_paused, request.user
    row.save()
    messages.success(request, f"“{row.name}” {'paused' if row.is_paused else 'resumed'}.")
    return redirect("tools:index")


@require_POST
@permission_required("tools.run_automation", raise_exception=True)
def recurring_run(request):
    made = services.make_due(user=request.user)
    messages.success(request, f"{len(made)} recurring invoice(s) made." if made else "No recurring invoice is due today.")
    return redirect("tools:index")


def _import_kind(request, kind):
    if kind not in dataio.KINDS:
        raise Http404
    if not request.user.has_perm(IMPORT_PERMS[kind]):
        raise PermissionDenied
    return dataio.KINDS[kind]


def import_template(request, kind):
    _import_kind(request, kind)
    response = HttpResponse(dataio.template_workbook(kind), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="sparkvy-{kind}-template.xlsx"'
    return response


def import_upload(request, kind):
    spec = _import_kind(request, kind)
    rows = None
    if request.method == "POST":
        upload = request.FILES.get("file")
        if upload is None or not upload.name.lower().endswith(".xlsx"):
            messages.error(request, "Choose an Excel .xlsx file.")
        elif upload.size > 5 * 1024 * 1024:
            messages.error(request, "The file is larger than 5 MB.")
        else:
            try:
                rows = dataio.read(kind, upload)
                request.session[SESSION_KEY.format(kind)] = [r for r in rows if r["status"] == "new"]
            except ValueError as error:
                messages.error(request, str(error))
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in ("new", "duplicate", "error")} if rows is not None else None
    return render(request, "tools/import.html", _ctx(page_title=f"Import {spec['label'].lower()}", kind=kind, spec=spec, rows=rows, counts=counts))


@require_POST
def import_confirm(request, kind):
    _import_kind(request, kind)
    rows = request.session.pop(SESSION_KEY.format(kind), None)
    if not rows:
        messages.error(request, "Nothing to import. Upload the file again.")
        return redirect("tools:import", kind=kind)
    made, skipped = dataio.create(kind, rows, user=request.user)
    messages.success(request, f"{len(made)} added." + (f" {skipped} skipped because they changed or already exist." if skipped else ""))
    return redirect("parties:index" if kind == "parties" else "items:index")


@permission_required("billing.view_reports", raise_exception=True)
def tally(request):
    today = timezone.localdate()
    try:
        start = datetime.date.fromisoformat(request.GET.get("from") or "") 
    except ValueError:
        start = FinancialYear.bounds(today)[0]
    try:
        end = datetime.date.fromisoformat(request.GET.get("to") or "")
    except ValueError:
        end = today
    vouchers = Voucher.objects.filter(date__range=(start, end)).prefetch_related("entries__account", "entries__party").order_by("date", "created_at")
    xml = dataio.tally_xml(vouchers, CompanyProfile.get().legal_name)
    audit.record(AuditLog.Action.EXPORT, object_type="tally", object_label=f"{start} to {end}")
    response = HttpResponse(xml, content_type="application/xml; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="sparkvy-tally-{start}-{end}.xml"'
    return response
