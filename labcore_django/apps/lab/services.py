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


# ---- who works on a test ---------------------------------------------------------------------------------------------
OPEN_FOR_WORK = (S.PENDING, S.IN_TESTING, S.ON_HOLD, S.COMPLETED)


def testers():
    """Active staff who can run tests (the people a test can be given to)."""
    from django.contrib.auth import get_user_model
    from django.db.models import Q
    User = get_user_model()
    can_test = Q(groups__permissions__codename="start_test", groups__permissions__content_type__app_label="lab") | Q(is_superuser=True)
    return User.objects.filter(is_active=True).filter(can_test).distinct().order_by("first_name", "username")


def _name(user):
    return (user.get_full_name() or user.username) if user else "nobody"


def take_job(job: TestJob, user) -> TestJob:
    """A tester takes a waiting test. Safe if two people press Take at the same moment: the first one wins."""
    if not user.has_perm("lab.take_testjob"):
        raise PermissionDenied
    with transaction.atomic():
        job = TestJob.objects.select_for_update(of=("self",)).select_related("assigned_to").get(pk=job.pk)
        if job.status not in OPEN_FOR_WORK:
            raise ValidationError("This test is closed.")
        if job.assigned_to_id and job.assigned_to_id != user.pk:
            raise ValidationError(f"{job.job_code} is already taken by {_name(job.assigned_to)}.")
        if job.assigned_to_id != user.pk:
            job.assigned_to, job.updated_by = user, user
            job.save(update_fields=["assigned_to", "updated_by", "updated_at"])
            audit.record(AuditLog.Action.UPDATE, job, changes={"assigned_to": [None, user.username], "via": "taken"})
    return job


def assign_job(job: TestJob, assignee, user) -> TestJob:
    """Owner gives a test to a tester (or takes it back with assignee=None)."""
    if not user.has_perm("lab.assign_testjob"):
        raise PermissionDenied
    if assignee is not None and not testers().filter(pk=assignee.pk).exists():
        raise ValidationError("Choose someone who can run tests.")
    with transaction.atomic():
        job = TestJob.objects.select_for_update(of=("self",)).select_related("assigned_to").get(pk=job.pk)
        if job.status not in OPEN_FOR_WORK:
            raise ValidationError("This test is closed.")
        before = job.assigned_to.username if job.assigned_to else None
        if job.assigned_to_id != (assignee.pk if assignee else None):
            job.assigned_to, job.updated_by = assignee, user
            job.save(update_fields=["assigned_to", "updated_by", "updated_at"])
            audit.record(AuditLog.Action.UPDATE, job, changes={"assigned_to": [before, assignee.username if assignee else None]})
    return job


def save_intake(job: TestJob, user, cleaned: dict, files: dict) -> TestJob:
    """The test's detail fields (normally given at reception or on the customer form), filled or corrected by the lab."""
    from apps.forms_builder import dynamic
    if not user.has_perm("lab.enter_results"):
        raise PermissionDenied
    with transaction.atomic():
        job = TestJob.objects.select_for_update().get(pk=job.pk)
        if job.status not in (S.PENDING, S.IN_TESTING, S.ON_HOLD):
            raise ValidationError("Details can only be changed before the test is completed.")
        specs = job.specs("intake")
        before = dict(job.intake_data)
        data = {**before, **{k: v for k, v in dynamic.to_json(specs, cleaned).items() if k not in dynamic.file_keys(specs)}}
        for key, upload in files.items():
            if upload:
                stored = save_upload(upload, customer_id=job.customer_id, user=user)
                data[key] = {"file_id": str(stored.pk), "name": stored.original_name}
        job.intake_data, job.updated_by = data, user
        job.save(update_fields=["intake_data", "updated_by", "updated_at"])
        changed = {k: [before.get(k), v] for k, v in data.items() if before.get(k) != v}
        if changed:
            audit.record(AuditLog.Action.UPDATE, job, changes={"details": changed})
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
