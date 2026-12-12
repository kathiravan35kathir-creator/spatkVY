"""The only place test job status changes. Every change writes a status log row and an audit row."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core import audit, context
from apps.core.models import AuditLog
from apps.files.services import save_upload

from .models import TestJob, TestJobAttachment, TestJobStatusLog

S = TestJob.Status
TRANSITIONS = {
    (S.PENDING, S.IN_TESTING): "lab.start_test",
    (S.IN_TESTING, S.COMPLETED): "lab.start_test",
    (S.COMPLETED, S.REPORT_UPLOADED): "lab.upload_report",
    (S.COMPLETED, S.IN_TESTING): "lab.start_test",          # re-test, note required
    (S.REPORT_UPLOADED, S.IN_TESTING): "lab.cancel_testjob",  # Owner re-opens, note required
    (S.PENDING, S.CANCELLED): "lab.cancel_testjob",
    (S.IN_TESTING, S.CANCELLED): "lab.cancel_testjob",
    (S.COMPLETED, S.CANCELLED): "lab.cancel_testjob",
    (S.PENDING, S.ON_HOLD): "lab.reject_testjob",
    (S.IN_TESTING, S.ON_HOLD): "lab.reject_testjob",
    (S.ON_HOLD, S.PENDING): "lab.reject_testjob",
    (S.ON_HOLD, S.IN_TESTING): "lab.start_test",
    (S.PENDING, S.REJECTED): "lab.reject_testjob",
    (S.IN_TESTING, S.REJECTED): "lab.reject_testjob",
    (S.ON_HOLD, S.REJECTED): "lab.reject_testjob",
    (S.ON_HOLD, S.CANCELLED): "lab.cancel_testjob",
}
NOTE_REQUIRED = {(S.COMPLETED, S.IN_TESTING), (S.REPORT_UPLOADED, S.IN_TESTING), (S.PENDING, S.CANCELLED), (S.IN_TESTING, S.CANCELLED),
                 (S.COMPLETED, S.CANCELLED), (S.ON_HOLD, S.CANCELLED),
                 (S.PENDING, S.ON_HOLD), (S.IN_TESTING, S.ON_HOLD),  # why is it on hold
                 (S.PENDING, S.REJECTED), (S.IN_TESTING, S.REJECTED), (S.ON_HOLD, S.REJECTED)}  # rejection reason
ACTION_LABELS = {
    S.IN_TESTING: "Start test", S.COMPLETED: "Mark complete", S.REPORT_UPLOADED: "Upload report", S.CANCELLED: "Cancel test",
    S.ON_HOLD: "Put on hold", S.REJECTED: "Reject", S.PENDING: "Release hold",
}


def allowed_next(job: TestJob, user) -> list[tuple[str, str, bool]]:
    """(status, button label, note required) the user may move this job to."""
    options = []
    for (old, new), perm in TRANSITIONS.items():
        if old == job.status and user.has_perm(perm):
            if new == S.IN_TESTING and not job.sample.received_at:
                continue
            if (old, new) in {(S.COMPLETED, S.IN_TESTING), (S.REPORT_UPLOADED, S.IN_TESTING)}:
                label = "Re-test"
            elif (old, new) == (S.ON_HOLD, S.IN_TESTING):
                label = "Resume test"
            else:
                label = ACTION_LABELS[new]
            options.append((new, label, (old, new) in NOTE_REQUIRED))
    return options


def change_status(job: TestJob, new_status: str, user, *, note: str = "", report_upload=None) -> TestJob:
    with transaction.atomic():
        job = TestJob.objects.select_for_update().select_related("sample").get(pk=job.pk)
        old = job.status
        key = (old, new_status)
        perm = TRANSITIONS.get(key)
        if perm is None:
            raise ValidationError(f"A test cannot move from {S(old).label} to {S(new_status).label}.")
        if not user.has_perm(perm):
            raise PermissionDenied
        if key in NOTE_REQUIRED and not note.strip():
            raise ValidationError("Please add a note explaining this change.")
        if new_status == S.IN_TESTING and not job.sample.received_at:
            raise ValidationError("Mark the sample as received before starting a test.")
        now = timezone.now()
        if new_status == S.IN_TESTING:
            job.started_at = job.started_at or now
            job.completed_at = None if old != S.PENDING else job.completed_at
            job.assigned_to = job.assigned_to or user
        elif new_status == S.COMPLETED:
            missing = [f["label"] for f in job.specs("result") if f["required"] and job.result_data.get(f["key"]) in (None, "", [])]
            if missing:
                raise ValidationError("Enter the required results first: " + ", ".join(missing))
            job.completed_at = now
        elif new_status == S.REPORT_UPLOADED:
            if report_upload is None:
                raise ValidationError("Choose the signed report PDF to upload.")
            stored = save_upload(report_upload, customer_id=job.customer_id, user=user, allowed_ext=["pdf"], max_mb=25)
            TestJobAttachment.objects.create(job=job, customer_id=job.customer_id, file=stored, kind=TestJobAttachment.Kind.REPORT,
                                             visible_to_customer=True, created_by=user, updated_by=user)
            job.report_file, job.report_uploaded_at = stored, now
        job.status, job.updated_by = new_status, user
        job.save()
        TestJobStatusLog.objects.create(job=job, customer_id=job.customer_id, old_status=old, new_status=new_status,
                                        changed_by=user, note=note.strip()[:500], ip=context.current().ip)
        audit.record(AuditLog.Action.STATUS, job, changes={"status": [old, new_status], "note": note.strip()[:200]})
        if new_status == S.REPORT_UPLOADED:
            transaction.on_commit(lambda: notify_report_ready(job.pk))
    return job


def save_results(job: TestJob, user, cleaned: dict, files: dict, notes: str | None = None) -> TestJob:
    from apps.forms_builder import dynamic
    if not user.has_perm("lab.enter_results"):
        raise PermissionDenied
    with transaction.atomic():
        job = TestJob.objects.select_for_update().get(pk=job.pk)
        if job.status not in (S.IN_TESTING, S.COMPLETED):
            raise ValidationError("Start the test before entering results.")
        specs = job.specs("result")
        before = dict(job.result_data)
        data = {**before, **dynamic.to_json(specs, cleaned)}
        for key, upload in files.items():
            if upload:
                stored = save_upload(upload, customer_id=job.customer_id, user=user)
                TestJobAttachment.objects.create(job=job, customer_id=job.customer_id, file=stored, kind=TestJobAttachment.Kind.RAW,
                                                 created_by=user, updated_by=user)
                data[key] = {"file_id": str(stored.pk), "name": stored.original_name}
        job.result_data = data
        if notes is not None:
            job.lab_notes = notes[:4000]
        job.updated_by = user
        job.save(update_fields=["result_data", "lab_notes", "updated_by", "updated_at"])
        changed = {k: [before.get(k), v] for k, v in data.items() if before.get(k) != v}
        if changed:
            audit.record(AuditLog.Action.UPDATE, job, changes={"results": changed})
    return job


def notify_report_ready(job_id):
    from django.conf import settings
    from apps.notify import service as notify
    job = TestJob.objects.select_related("sample__request").get(pk=job_id)
    request = job.sample.request
    notify.send("report_ready", mobile=request.mobile, email=request.email, customer=job.customer, related=job, context={
        "name": request.contact_name, "sample_code": job.sample.sample_code, "test": job.test_name,
        "url": f"{settings.PORTAL_BASE_URL}/",
    })
