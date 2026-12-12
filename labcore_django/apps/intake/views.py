import segno
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import ListView

from apps.core.exports import ExcelExportMixin
from apps.core.models import CompanyProfile
from apps.parties.models import Contact, Party

from . import services
from .forms import ReceiveSampleForm, SendFormLinkForm
from .models import FormLink, Sample, SampleRequest


def _date_filter(qs, request, field):
    if request.GET.get("from"):
        qs = qs.filter(**{f"{field}__date__gte": request.GET["from"]})
    if request.GET.get("to"):
        qs = qs.filter(**{f"{field}__date__lte": request.GET["to"]})
    return qs


class FormLinkListView(PermissionRequiredMixin, ExcelExportMixin, ListView):
    permission_required = "intake.view_formlink"
    template_name = "intake/formlink_list.html"
    context_object_name = "links"
    paginate_by = 25
    export_filename = "form-links"
    export_headers = ["Created", "Customer", "Contact", "Mobile", "Email", "Tests", "Status", "Expires", "Opened", "Submitted", "Sent by"]

    def get_queryset(self):
        qs = FormLink.objects.select_related("created_by").prefetch_related("test_types")
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(customer_name__icontains=q) | Q(contact_name__icontains=q) | Q(mobile__icontains=q) | Q(email__icontains=q))
        status = self.request.GET.get("status")
        now = timezone.now()
        if status == "expired":
            qs = qs.filter(Q(status=FormLink.Status.EXPIRED) | Q(status__in=[FormLink.Status.SENT, FormLink.Status.OPENED], expires_at__lte=now))
        elif status in (FormLink.Status.SENT, FormLink.Status.OPENED):
            qs = qs.filter(status=status, expires_at__gt=now)
        elif status:
            qs = qs.filter(status=status)
        return _date_filter(qs, self.request, "created_at")

    def export_rows(self, queryset):
        for link in queryset:
            yield [link.created_at, link.customer_name, link.contact_name, link.mobile, link.email, ", ".join(t.name for t in link.test_types.all()),
                   link.display_status, link.expires_at, link.opened_at, link.submitted_at, link.created_by.username if link.created_by else ""]

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "page_title": "Form links", "active_module": "form_links", "statuses": FormLink.Status.choices}


def _customer_and_contact(cleaned, user):
    customer = cleaned.get("customer")
    if customer is None:
        customer = Party.objects.create(party_name=cleaned["customer_name"].strip(), party_type=Party.PartyType.CUSTOMER,
                                        phone_number=cleaned["mobile"], email=cleaned.get("email", ""), contact_person=cleaned["contact_name"],
                                        notes="Created when sending a sample form link.", created_by=user, updated_by=user)
    contact = Contact.objects.filter(customer=customer, mobile=cleaned["mobile"]).first()
    if contact is None:
        contact = Contact.objects.create(customer=customer, name=cleaned["contact_name"], mobile=cleaned["mobile"], email=cleaned.get("email", ""),
                                         is_primary=not customer.contacts.exists(), created_by=user, updated_by=user)
    elif cleaned.get("email") and contact.email != cleaned["email"]:
        contact.email, contact.updated_by = cleaned["email"], user
        contact.save()
    return customer, contact


@permission_required("intake.add_formlink", raise_exception=True)
def send_form_link(request):
    company = CompanyProfile.get()
    form = SendFormLinkForm(request.POST or None, default_hours=company.form_link_hours, initial={"customer": request.GET.get("customer")})
    if request.method == "POST" and form.is_valid():
        fill_here = request.POST.get("action") == "fill_here"
        with transaction.atomic():
            customer, contact = _customer_and_contact(form.cleaned_data, request.user)
            link, raw = services.create_form_link(customer=customer, contact=contact, test_types=list(form.cleaned_data["test_types"]),
                                                  user=request.user, hours=form.cleaned_data["hours"],
                                                  allow_add_forms=form.cleaned_data["allow_add_forms"], send=not fill_here,
                                                  source="staff" if fill_here else "link")
        if fill_here:
            return render(request, "intake/fill_here.html", {"url": services.form_url(raw), "link": link, "page_title": "Fill the form now", "active_module": "form_links"})
        messages.success(request, f"Form link sent to {contact.name} on WhatsApp{' and email' if contact.email else ''}.")
        return redirect("intake:links")
    return render(request, "intake/send_form_link.html", {"form": form, "page_title": "Send form link", "active_module": "form_links"})


@require_POST
@permission_required("intake.add_formlink", raise_exception=True)
def resend_form_link(request, pk):
    old = get_object_or_404(FormLink, pk=pk)
    if old.status == FormLink.Status.SUBMITTED:
        messages.error(request, "That link was already used. Send a new link instead.")
        return redirect("intake:links")
    with transaction.atomic():
        services.revoke(old, request.user)
        contact = old.contact or Contact.objects.filter(customer_id=old.customer_id, mobile=old.mobile).first() or Contact.objects.create(
            customer_id=old.customer_id, name=old.contact_name, mobile=old.mobile, email=old.email, created_by=request.user, updated_by=request.user)
        services.create_form_link(customer=old.customer, contact=contact, test_types=list(old.test_types.all()), user=request.user,
                                  allow_add_forms=old.allow_add_forms)
    messages.success(request, f"A new link was sent to {old.contact_name}. The old link no longer works.")
    return redirect("intake:links")


@require_POST
@permission_required("intake.revoke_formlink", raise_exception=True)
def revoke_form_link(request, pk):
    link = get_object_or_404(FormLink, pk=pk)
    services.revoke(link, request.user)
    messages.success(request, "Link cancelled. The customer can no longer open it.")
    return redirect("intake:links")


class RequestListView(PermissionRequiredMixin, ExcelExportMixin, ListView):
    permission_required = "intake.view_samplerequest"
    template_name = "intake/request_list.html"
    context_object_name = "requests"
    paginate_by = 25
    export_filename = "sample-requests"
    export_headers = ["Request no", "Submitted", "Customer", "Contact", "Mobile", "Reference", "Samples", "Tests", "Status"]

    def get_queryset(self):
        qs = SampleRequest.objects.annotate(sample_count=Count("samples", distinct=True), test_count=Count("samples__jobs", distinct=True)).order_by("-submitted_at")
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(request_no__icontains=q) | Q(customer_name__icontains=q) | Q(contact_name__icontains=q) | Q(mobile__icontains=q)
                           | Q(samples__sample_code__icontains=q) | Q(customer_reference__icontains=q)).distinct()
        if self.request.GET.get("status"):
            qs = qs.filter(status=self.request.GET["status"])
        return _date_filter(qs, self.request, "submitted_at")

    def export_rows(self, queryset):
        for r in queryset:
            yield [r.request_no, r.submitted_at, r.customer_name, r.contact_name, r.mobile, r.customer_reference, r.sample_count, r.test_count, r.get_status_display()]

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "page_title": "Sample requests", "active_module": "requests", "statuses": SampleRequest.Status.choices}


@permission_required("intake.view_samplerequest", raise_exception=True)
def request_detail(request, pk):
    sample_request = get_object_or_404(SampleRequest.objects.select_related("form_link"), pk=pk)
    samples = sample_request.samples.prefetch_related("jobs").select_related("received_by")
    from apps.billing.services import payment_status_for_request
    billing_docs = sample_request.billing_documents.exclude(status="cancelled").order_by("-created_at")
    return render(request, "intake/request_detail.html", {
        "req": sample_request, "samples": samples, "receive_form": ReceiveSampleForm(),
        "payment_status": payment_status_for_request(sample_request), "billing_docs": billing_docs,
        "receipts": sample_request.payments.filter(status="posted"),
        "page_title": sample_request.request_no, "active_module": "requests",
    })


@require_POST
@permission_required("intake.receive_sample", raise_exception=True)
def receive_sample(request, pk):
    sample = get_object_or_404(Sample, pk=pk)
    form = ReceiveSampleForm(request.POST)
    if form.is_valid():
        if sample.received_at:
            messages.info(request, f"{sample.sample_code} was already received.")
        else:
            services.receive_sample(sample, request.user, form.cleaned_data["condition"], form.cleaned_data["location"])
            messages.success(request, f"{sample.sample_code} received. Test due dates are set.")
    next_url = request.POST.get("next", "")
    if next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)
    return redirect("intake:request_detail", pk=sample.request_id)


def _qr_svg(text, scale=3):
    return segno.make(text, error="m").svg_inline(scale=scale, border=1)


@permission_required("intake.view_sample", raise_exception=True)
def labels(request, pk):
    """Printable QR labels for every sample in a request (or ?sample=<id> for one)."""
    from django.conf import settings
    sample_request = get_object_or_404(SampleRequest, pk=pk)
    samples = sample_request.samples.prefetch_related("jobs")
    if request.GET.get("sample"):
        samples = samples.filter(pk=request.GET["sample"])
    from apps.core.models import DocumentTemplate
    chosen = request.GET.get("template")
    template = DocumentTemplate.for_kind("label", chosen if chosen and chosen.isdigit() else None)
    rows = [{"sample": s, "qr": _qr_svg(f"{settings.ADMIN_BASE_URL}/lab/s/{s.sample_code}/"),
             "tests": ", ".join(j.test_name for j in s.jobs.all())} for s in samples]
    return render(request, "intake/labels.html", {
        "req": sample_request, "rows": rows, "t": template.values(), "template": template,
        "label_templates": DocumentTemplate.objects.filter(kind="label"), "page_title": f"Labels {sample_request.request_no}"})
