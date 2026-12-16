from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core import audit
from apps.core.exports import xlsx_response
from apps.core.models import AuditLog
from apps.forms_builder import dynamic
from apps.forms_builder.models import TestType
from apps.files.services import save_upload
from apps.intake.forms import ReceiveSampleForm
from apps.intake.models import Sample, SampleRequest
from apps.parties.models import Party

from . import queries, services
from .forms import AttachmentForm, BoardFilterForm, StatusChangeForm
from .models import TestJob, TestJobAttachment


@permission_required("lab.view_testjob", raise_exception=True)
def panel(request):
    """Mobile-first lab panel: scan a QR label or type a Sample / Job ID."""
    q = request.GET.get("q", "").strip().upper()
    results = []
    if q:
        sample = Sample.objects.filter(sample_code=q).first()
        if sample:
            return redirect("lab:sample", code=sample.sample_code)
        job = TestJob.objects.filter(job_code=q).first()
        if job:
            return redirect("lab:job", pk=job.pk)
        results = Sample.objects.filter(Q(sample_code__icontains=q) | Q(request__customer_name__icontains=q) | Q(request__request_no__icontains=q)).select_related("request")[:20]
    mine = TestJob.objects.filter(assigned_to=request.user, status=TestJob.Status.IN_TESTING).select_related("sample")[:20]
    return render(request, "lab/panel.html", {"q": q, "results": results, "mine": mine, "page_title": "Lab panel", "active_module": "lab_panel"})


@permission_required("lab.view_testjob", raise_exception=True)
def sample_detail(request, code):
    sample = get_object_or_404(Sample.objects.select_related("request", "received_by"), sample_code=code.upper())
    jobs = sample.jobs.select_related("assigned_to")
    from apps.billing.services import payment_status_for_request
    return render(request, "lab/sample.html", {"sample": sample, "jobs": jobs, "receive_form": ReceiveSampleForm(),
                                               "payment_status": payment_status_for_request(sample.request),
                                               "page_title": sample.sample_code, "active_module": "lab_panel"})


def _job(pk):
    return get_object_or_404(TestJob.objects.select_related("sample__request", "assigned_to", "test_type"), pk=pk)


@permission_required("lab.view_testjob", raise_exception=True)
def job_detail(request, pk):
    job = _job(pk)
    result_specs = job.specs("result")
    result_form = None
    if job.status in (TestJob.Status.IN_TESTING, TestJob.Status.COMPLETED) and request.user.has_perm("lab.enter_results"):
        initial = {k: v for k, v in job.result_data.items() if not isinstance(v, dict)}
        result_form = dynamic.form_class_for(result_specs)(initial=initial, prefix="r")
    return render(request, "lab/job.html", _job_context(request, job, result_form))


@permission_required("lab.view_testjob", raise_exception=True)
def job_report_pdf(request, pk):
    """The test report from the entered results, laid out by a "Test report" template, for printing and signing."""
    from apps.billing.pdf import PdfUnavailable
    from apps.core.models import DocumentTemplate
    from django.http import HttpResponse
    from . import report_pdf
    job = _job(pk)
    chosen = request.GET.get("template")
    template = DocumentTemplate.for_kind("test_report", chosen if chosen and chosen.isdigit() else None)
    try:
        data = report_pdf.report_pdf(job, template)
    except PdfUnavailable as error:
        messages.error(request, str(error))
        return redirect("lab:job", pk=pk)
    audit.record(AuditLog.Action.FILE_DOWNLOAD, job, changes={"pdf": "test report", "template": template.name})
    response = HttpResponse(data, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="Report {job.job_code}.pdf"'
    return response


def _job_context(request, job, result_form, intake_form=None):
    from apps.core.models import DocumentTemplate
    return {
        "print_templates": DocumentTemplate.objects.filter(kind="test_report"),
        "job": job, "sample": job.sample, "page_title": job.job_code, "active_module": "lab_panel",
        "intake_rows": dynamic.display_rows(job.specs("intake"), job.intake_data),
        "result_rows": dynamic.display_rows(job.specs("result"), job.result_data),
        "result_form": result_form, "actions": services.allowed_next(job, request.user),
        "history": job.status_logs.select_related("changed_by"), "attachments": job.attachments.select_related("file"),
        "attachment_form": AttachmentForm(), "status_form": StatusChangeForm(),
        "intake_form": intake_form if intake_form is not None else _intake_form(request, job),
        "can_take": request.user.has_perm("lab.take_testjob") and job.status in services.OPEN_FOR_WORK and not job.assigned_to_id,
        "testers": services.testers() if request.user.has_perm("lab.assign_testjob") and job.status in services.OPEN_FOR_WORK else None,
    }


def _intake_form(request, job, data=None, files=None):
    """Form for the test's detail fields, while the test is still open and the user may enter results."""
    specs = job.specs("intake")
    if not specs or job.status not in (TestJob.Status.PENDING, TestJob.Status.IN_TESTING, TestJob.Status.ON_HOLD)             or not request.user.has_perm("lab.enter_results"):
        return None
    initial = {k: v for k, v in job.intake_data.items() if not isinstance(v, dict)}
    form = dynamic.form_class_for(specs)(data=data, files=files, initial=initial, prefix="d")
    for field in form.fields.values():
        field.required = False
    return form


@require_POST
@permission_required("lab.view_testjob", raise_exception=True)
def job_status(request, pk):
    job = _job(pk)
    form = StatusChangeForm(request.POST, request.FILES)
    if form.is_valid():
        try:
            services.change_status(job, form.cleaned_data["new_status"], request.user, note=form.cleaned_data["note"], report_upload=form.cleaned_data.get("report"))
        except PermissionDenied:
            raise
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            job.refresh_from_db()
            messages.success(request, f"{job.job_code} is now {job.get_status_display()}.")
    else:
        messages.error(request, "Choose a valid action.")
    return redirect("lab:job", pk=job.pk)


@require_POST
@permission_required("lab.enter_results", raise_exception=True)
def job_results(request, pk):
    job = _job(pk)
    specs = job.specs("result")
    form = dynamic.form_class_for(specs)(request.POST, request.FILES, prefix="r")
    if form.is_valid():
        files = {k: form.cleaned_data.get(k) for k in dynamic.file_keys(specs)}
        try:
            services.save_results(job, request.user, form.cleaned_data, files, notes=request.POST.get("lab_notes"))
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "Results saved.")
            return redirect("lab:job", pk=job.pk)
    return render(request, "lab/job.html", _job_context(request, job, form), status=400)


@require_POST
@permission_required("lab.enter_results", raise_exception=True)
def job_attachment(request, pk):
    job = _job(pk)
    form = AttachmentForm(request.POST, request.FILES)
    if form.is_valid():
        try:
            stored = save_upload(form.cleaned_data["file"], customer_id=job.customer_id, user=request.user)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            TestJobAttachment.objects.create(job=job, customer_id=job.customer_id, file=stored, kind=form.cleaned_data["kind"],
                                             created_by=request.user, updated_by=request.user)
            messages.success(request, "File attached.")
    return redirect("lab:job", pk=job.pk)


BOARD_HEADERS = ["Job ID", "Sample ID", "Request", "Customer", "Material", "Test", "Status", "Received", "Due", "Overdue", "Assigned to", "Started", "Completed", "Report uploaded"]


@permission_required("lab.view_testjob", raise_exception=True)
def board(request):
    form = BoardFilterForm(request.GET or None)
    data = form.cleaned_data if form.is_valid() else {}
    jobs = queries.filter_jobs(TestJob.objects.filter(is_deleted=False).select_related("sample__request", "assigned_to"), data)
    if request.GET.get("export") == "xlsx":
        return xlsx_response("test-jobs", BOARD_HEADERS, (
            [j.job_code, j.sample.sample_code, j.sample.request.request_no, j.sample.request.customer_name, j.sample.material, j.test_name,
             j.get_status_display(), j.sample.received_at, j.due_date, j.is_overdue, j.assigned_to.username if j.assigned_to else "",
             j.started_at, j.completed_at, j.report_uploaded_at] for j in jobs.order_by("due_date", "job_code")))
    view = request.GET.get("view", "table")
    jobs = jobs.order_by("due_date", "job_code")[:500]
    columns = [(value, label, [j for j in jobs if j.status == value]) for value, label in TestJob.Status.choices if value not in TestJob.CLOSED_WITHOUT_REPORT]
    return render(request, "lab/board.html", {
        "form": form, "jobs": jobs, "columns": columns, "view": view, "page_title": "Test tracker", "active_module": "board",
        "test_types": TestType.objects.filter(is_deleted=False), "customers": Party.objects.filter(is_deleted=False, party_type__in=["customer", "both"]).order_by("party_name"),
        "export_query": request.GET.urlencode(),
    })


def _dashboard_context():
    from django.utils import timezone
    counts = queries.dashboard_counts()
    return {
        "counts": counts, "pipeline": queries.live_pipeline(counts),
        "team": queries.team_workload(), "inward": queries.todays_inward(),
        "overdue_jobs": TestJob.objects.filter(queries.overdue_q()).select_related("sample__request").order_by("due_date")[:10],
        "recent_requests": SampleRequest.objects.prefetch_related("samples")[:8],
        "live_samples": queries.live_samples(), "live_events": queries.live_events(), "stages": queries.STAGES,
        "now": timezone.localtime(),
    }


def dashboard(request):
    """Owner / Accounts: the lab dashboard. Testers land on My work, reception on New sample entry."""
    user = request.user
    if not user.has_perm("lab.view_testjob"):
        if user.has_perm("intake.record_inward"):
            return redirect("intake:inward_new")
        raise PermissionDenied
    if user.has_perm("lab.take_testjob") and not user.has_perm("lab.assign_testjob"):
        return redirect("lab:my_work")
    return render(request, "lab/dashboard.html", {**_dashboard_context(), "page_title": "Dashboard", "active_module": "dashboard"})


def dashboard_live(request):
    """HTML fragment polled every 15 s by static/js/app.js."""
    if not request.user.has_perm("lab.view_testjob"):
        raise PermissionDenied
    return render(request, "lab/_dashboard_live.html", _dashboard_context())


def search(request):
    """Top-bar search: jump straight to a Sample / Job / Request ID, otherwise list matches."""
    q = request.GET.get("q", "").strip()
    if not q:
        return redirect("core:dashboard")
    code = q.upper()
    if request.user.has_perm("lab.view_testjob"):
        sample = Sample.objects.filter(sample_code=code).first()
        if sample:
            return redirect("lab:sample", code=sample.sample_code)
        job = TestJob.objects.filter(job_code=code).first()
        if job:
            return redirect("lab:job", pk=job.pk)
    if request.user.has_perm("intake.view_samplerequest"):
        req = SampleRequest.objects.filter(request_no=code).first()
        if req:
            return redirect(req.get_absolute_url())
    samples = Sample.objects.filter(Q(sample_code__icontains=q) | Q(request__customer_name__icontains=q) | Q(material__icontains=q)).select_related("request")[:25] if request.user.has_perm("intake.view_sample") else []
    parties = Party.objects.filter(is_deleted=False).filter(Q(party_name__icontains=q) | Q(phone_number__icontains=q) | Q(party_code__icontains=q))[:25] if request.user.has_perm("parties.view_party") else []
    return render(request, "lab/search.html", {"q": q, "samples": samples, "parties": parties, "page_title": "Search", "active_module": ""})



def _back(request, job):
    nxt = request.POST.get("next", "")
    return redirect(nxt) if nxt.startswith("/") and not nxt.startswith("//") else redirect("lab:job", pk=job.pk)


@require_POST
@permission_required("lab.take_testjob", raise_exception=True)
def job_take(request, pk):
    job = _job(pk)
    try:
        services.take_job(job, request.user)
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    else:
        messages.success(request, f"{job.job_code} ({job.test_name}) is now yours.")
    return _back(request, job)


@require_POST
@permission_required("lab.assign_testjob", raise_exception=True)
def job_assign(request, pk):
    job = _job(pk)
    raw = request.POST.get("assigned_to", "")
    assignee = services.testers().filter(pk=raw).first() if raw.isdigit() else None
    if raw and assignee is None:
        messages.error(request, "Choose someone who can run tests.")
        return _back(request, job)
    try:
        services.assign_job(job, assignee, request.user)
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    else:
        who = (assignee.get_full_name() or assignee.username) if assignee else "nobody (waiting to be taken)"
        messages.success(request, f"{job.job_code} is assigned to {who}.")
    return _back(request, job)


@require_POST
@permission_required("lab.enter_results", raise_exception=True)
def job_intake(request, pk):
    job = _job(pk)
    form = _intake_form(request, job, request.POST, request.FILES)
    if form is None:
        raise PermissionDenied
    if form.is_valid():
        specs = job.specs("intake")
        try:
            services.save_intake(job, request.user, form.cleaned_data, {k: form.cleaned_data.get(k) for k in dynamic.file_keys(specs)})
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "Test details saved.")
            return redirect("lab:job", pk=job.pk)
    return render(request, "lab/job.html", _job_context(request, job, None, intake_form=form), status=400)


def _my_work_context(user):
    return {"work": queries.my_work(user), "queue": queries.waiting_queue(), "can_take": user.has_perm("lab.take_testjob")}


@permission_required("lab.view_testjob", raise_exception=True)
def my_work(request):
    return render(request, "lab/my_work.html", {**_my_work_context(request.user), "page_title": "My work", "active_module": "my_work"})


@permission_required("lab.view_testjob", raise_exception=True)
def my_work_live(request):
    """HTML fragment polled by static/js/app.js so the page keeps itself up to date."""
    return render(request, "lab/_my_work_live.html", _my_work_context(request.user))
