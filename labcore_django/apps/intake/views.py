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
from . import public_forms as pf
from .forms import InwardForm, ReceiveSampleForm, SendFormLinkForm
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
        qs = FormLink.objects.select_related("created_by", "sample_request").prefetch_related("test_types")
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
                                        notes="Created at sample intake.", created_by=user, updated_by=user)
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
        return _after_send(request, link, raw, contact.name, bool(contact.email))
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
        link, raw = services.create_form_link(customer=old.customer, contact=contact, test_types=list(old.test_types.all()), user=request.user,
                                              allow_add_forms=old.allow_add_forms)
    messages.info(request, "The old link no longer works.")
    return _after_send(request, link, raw, old.contact_name, bool(contact.email))


def _after_send(request, link, raw, name, has_email):
    """Say truthfully what went out. If WhatsApp is not set up, show the link so staff can send it themselves."""
    from apps.notify.providers.registry import is_live
    live = [label for channel, label in (("whatsapp", "WhatsApp"), ("email", "email")) if (channel != "email" or has_email) and is_live(channel)]
    if not live:
        return render(request, "intake/fill_here.html", {"url": services.form_url(raw), "link": link, "not_sent": True,
                                                         "page_title": "Send this link yourself", "active_module": "form_links"})
    messages.success(request, f"Form link sent to {name} by {' and '.join(live)}. Delivery shows in the Message log.")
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


# ---- Reception: samples arriving at the counter (replaces the paper / Excel inward ledger) -------------------------

def _inward_customer(cleaned, user):
    """The chosen or new customer, and the contact this parcel is from."""
    customer = cleaned.get("customer")
    if customer is not None and not cleaned.get("mobile"):
        return customer, customer.contacts.filter(is_deleted=False).order_by("-is_primary", "name").first()
    if customer is not None and not (cleaned.get("contact_name") or "").strip():
        cleaned = {**cleaned, "contact_name": customer.contact_person or customer.party_name}
    return _customer_and_contact(cleaned, user)


def _test_templates(allowed):
    from apps.forms_builder import dynamic
    out = []
    for type_id, (test_type, version) in allowed.items():
        form = dynamic.form_class_for(version.fields_for("intake"))(prefix="__P__")
        for field in form.fields.values():
            field.required = False
        out.append({"id": type_id, "test_type": test_type, "form": form})
    return out


@permission_required("intake.record_inward", raise_exception=True)
def inward_new(request):
    from apps.forms_builder import dynamic
    from apps.forms_builder.models import TestType
    allowed = pf.published_versions(TestType.objects.filter(is_active=True, is_deleted=False, current_version__gt=0).order_by("name"))
    form = InwardForm(request.POST or None, initial={"customer": request.GET.get("customer")})
    errors = []
    if request.method == "POST":
        blocks, errors = pf.bound_blocks(request.POST, request.FILES, allowed, material_form=pf.InwardMaterialForm, optional_tests=True)
        if not errors and form.is_valid() and pf.blocks_valid(blocks):
            materials = []
            for block in blocks:
                cd = block.form.cleaned_data
                entry = services.MaterialEntry(cd["material"], cd["description"], cd["quantity"], nature=cd["nature"] or "",
                                               elements_present=cd["elements_present"], safety_info=cd["safety_info"])
                for test in block.tests:
                    file_keys = dynamic.file_keys(test.specs)
                    entry.tests.append(services.TestEntry(
                        version=test.version, data=dynamic.to_json(test.specs, test.form.cleaned_data),
                        files={k: test.form.cleaned_data[k] for k in file_keys if test.form.cleaned_data.get(k)}))
                materials.append(entry)
            d = form.cleaned_data
            with transaction.atomic():
                customer, contact = _inward_customer(d, request.user)
                sample_request = services.record_inward(customer=customer, contact=contact, materials=materials, user=request.user,
                                                        reference=d["reference"], notes=d["notes"], condition=d["condition"], location=d["location"])
            messages.success(request, f"{sample_request.request_no} saved: {len(materials)} sample(s) received and sent to the lab.")
            return redirect("intake:inward_slip", pk=sample_request.pk)
        if not errors:
            errors.append("Please correct the highlighted fields.")
    else:
        blocks = [pf.MaterialBlock(0, pf.InwardMaterialForm(prefix="m0"))]
    return render(request, "intake/inward_form.html", {
        "form": form, "blocks": blocks, "errors": errors, "templates": _test_templates(allowed),
        "material_template": pf.InwardMaterialForm(prefix="m__M__"),
        "next_material": max([b.index for b in blocks], default=-1) + 1,
        "page_title": "New sample entry", "active_module": "inward",
    })


@permission_required("intake.record_inward", raise_exception=True)
def inward_slip(request, pk):
    sample_request = get_object_or_404(SampleRequest, pk=pk)
    samples = sample_request.samples.prefetch_related("jobs").select_related("received_by")
    return render(request, "intake/inward_slip.html", {"req": sample_request, "samples": samples,
                                                        "page_title": f"Entry {sample_request.request_no}", "active_module": "inward"})


class InwardRegisterView(PermissionRequiredMixin, ExcelExportMixin, ListView):
    """Every sample that physically arrived, newest first: the digital inward ledger."""
    permission_required = "intake.view_sample"
    template_name = "intake/inward_register.html"
    context_object_name = "samples"
    paginate_by = 50
    export_filename = "inward-register"
    export_headers = ["Received", "Entry no", "Sample ID", "Customer", "Contact", "Mobile", "Sample", "Quantity", "Nature",
                      "Tests", "Tests done", "Condition", "Kept at", "Reference", "Entered by"]

    def get_queryset(self):
        qs = (Sample.objects.filter(is_deleted=False, received_at__isnull=False)
              .select_related("request", "received_by").prefetch_related("jobs").order_by("-received_at"))
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(sample_code__icontains=q) | Q(request__request_no__icontains=q) | Q(request__customer_name__icontains=q)
                           | Q(material__icontains=q) | Q(request__customer_reference__icontains=q) | Q(request__mobile__icontains=q))
        return _date_filter(qs, self.request, "received_at")

    def export_rows(self, queryset):
        from apps.lab.models import TestJob
        for s in queryset:
            jobs = [j for j in s.jobs.all() if not j.is_deleted]
            done = sum(1 for j in jobs if j.status in (TestJob.Status.COMPLETED, TestJob.Status.REPORT_UPLOADED))
            yield [timezone.localtime(s.received_at), s.request.request_no, s.sample_code, s.request.customer_name, s.request.contact_name,
                   s.request.mobile, s.material, s.quantity, s.get_nature_display(), ", ".join(j.test_name for j in jobs), done,
                   s.condition_on_receipt, s.storage_location, s.request.customer_reference,
                   (s.received_by.get_full_name() or s.received_by.username) if s.received_by else ""]

    def get_context_data(self, **kwargs):
        from apps.lab.models import TestJob
        today = timezone.localdate()
        todays = Sample.objects.filter(is_deleted=False, received_at__date=today)
        return {**super().get_context_data(**kwargs), "page_title": "Inward register", "active_module": "inward_register",
                "done_statuses": [TestJob.Status.COMPLETED, TestJob.Status.REPORT_UPLOADED],
                "today_samples": todays.count(), "today_entries": todays.values("request").distinct().count(),
                "today_tests": TestJob.objects.filter(is_deleted=False, sample__in=todays).count()}
