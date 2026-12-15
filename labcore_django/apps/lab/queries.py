"""Dashboard and tracker queries shared by the lab views."""
from django.db.models import Count, Q
from django.utils import timezone

from apps.intake.models import Sample, SampleRequest

from .models import TestJob

S = TestJob.Status


def overdue_q():
    return Q(status__in=TestJob.OPEN_STATUSES, due_date__lt=timezone.localdate())


def dashboard_counts():
    today = timezone.localdate()
    jobs = TestJob.objects.filter(is_deleted=False).aggregate(
        pending=Count("pk", filter=Q(status=S.PENDING, sample__received_at__isnull=False)),
        awaiting_sample=Count("pk", filter=Q(status=S.PENDING, sample__received_at__isnull=True)),
        in_testing=Count("pk", filter=Q(status=S.IN_TESTING)),
        completed=Count("pk", filter=Q(status=S.COMPLETED)),
        report_uploaded=Count("pk", filter=Q(status=S.REPORT_UPLOADED)),
        overdue=Count("pk", filter=overdue_q()),
        due_today=Count("pk", filter=Q(status__in=TestJob.OPEN_STATUSES, due_date=today)),
    )
    in_lab = Sample.objects.filter(received_at__isnull=False, jobs__status__in=TestJob.OPEN_STATUSES).distinct().count()
    submitted_today = SampleRequest.objects.filter(submitted_at__date=today).count()
    return {**jobs, "materials_in_lab": in_lab, "submitted_today": submitted_today}


def filter_jobs(qs, data):
    if data.get("q"):
        q = data["q"].strip()
        qs = qs.filter(Q(job_code__icontains=q) | Q(sample__sample_code__icontains=q) | Q(sample__request__customer_name__icontains=q)
                       | Q(test_name__icontains=q) | Q(sample__material__icontains=q) | Q(sample__request__request_no__icontains=q))
    status = data.get("status")
    if status == "open":
        qs = qs.filter(status__in=TestJob.OPEN_STATUSES)
    elif status:
        qs = qs.filter(status=status)
    if data.get("test_type"):
        qs = qs.filter(test_type_id=data["test_type"])
    if data.get("customer"):
        qs = qs.filter(customer_id=data["customer"])
    if data.get("date_from"):
        qs = qs.filter(sample__request__submitted_at__date__gte=data["date_from"])
    if data.get("date_to"):
        qs = qs.filter(sample__request__submitted_at__date__lte=data["date_to"])
    if data.get("overdue"):
        qs = qs.filter(overdue_q())
    return qs


# ---- live sample feed (dashboard) ----------------------------------------------------------------------------
STAGES = ["Submitted", "Received", "Testing", "Report due", "Report ready"]
_CLOSED = (S.REJECTED, S.CANCELLED)


def sample_stage(sample, jobs) -> tuple[int, str]:
    """Where a sample is overall: (index into STAGES, label to show)."""
    if not sample.received_at:
        return 0, "Awaiting sample"
    active = [j.status for j in jobs if j.status not in _CLOSED]
    if not active:
        return 4, "Closed"
    if all(s == S.REPORT_UPLOADED for s in active):
        return 4, "Report ready"
    if all(s in (S.COMPLETED, S.REPORT_UPLOADED) for s in active):
        return 3, "Report due"
    if S.IN_TESTING in active:
        return 2, "Testing"
    if S.ON_HOLD in active:
        return 2, "On hold"
    if any(s in (S.COMPLETED, S.REPORT_UPLOADED) for s in active):
        return 2, "Testing"
    return 1, "Received"


def live_samples(limit=15, days=3):
    """Samples still in the lab or touched in the last few days, most recently active first."""
    from django.db.models import Max
    from django.db.models.functions import Greatest
    since = timezone.now() - timezone.timedelta(days=days)
    samples = (Sample.objects.filter(is_deleted=False)
               .filter(Q(jobs__status__in=TestJob.OPEN_STATUSES) | Q(jobs__status_logs__changed_at__gte=since)
                       | Q(received_at__gte=since) | Q(request__submitted_at__gte=since))
               .distinct()
               .annotate(last_change=Max("jobs__status_logs__changed_at"))
               .annotate(last_activity=Greatest("last_change", "received_at", "request__submitted_at"))
               .select_related("request")
               .order_by("-last_activity")[:limit])
    rows = []
    for sample in samples:
        jobs = [j for j in sample.jobs.all() if not j.is_deleted]
        index, label = sample_stage(sample, jobs)
        rows.append({"sample": sample, "jobs": jobs, "stage_index": index, "stage": label, "last_activity": sample.last_activity,
                     "steps": [(name, i < index, i == index) for i, name in enumerate(STAGES)]})
    return rows


def live_events(limit=15):
    """Latest stage changes and sample receipts, newest first."""
    from .models import TestJobStatusLog
    events = []
    for log in TestJobStatusLog.objects.select_related("job__sample", "changed_by").order_by("-changed_at")[:limit]:
        who = (log.changed_by.get_full_name() or log.changed_by.username) if log.changed_by else "Customer form"
        events.append({"at": log.changed_at, "sample_code": log.job.sample.sample_code, "job_id": log.job_id,
                       "test_name": log.job.test_name, "status": log.new_status,
                       "text": (f"{log.job.test_name}: {log.old_label} → {log.new_label}" if log.old_status
                                else f"{log.job.test_name}: registered ({log.new_label})"), "by": who, "note": log.note})
    for sample in Sample.objects.filter(received_at__isnull=False, is_deleted=False).select_related("received_by").order_by("-received_at")[:limit]:
        who = (sample.received_by.get_full_name() or sample.received_by.username) if sample.received_by else ""
        events.append({"at": sample.received_at, "sample_code": sample.sample_code, "job_id": None, "test_name": "",
                       "status": "received", "text": f"Sample received ({sample.material})", "by": who, "note": ""})
    events.sort(key=lambda e: e["at"], reverse=True)
    return events[:limit]


# ---- live test pipeline (dashboard) -------------------------------------------------------------------------------
PIPELINE = [  # (key, label, hint)  -- counts match the metric cards above the pipeline
    ("awaiting", "Awaiting sample", "Form sent, sample not here yet"),
    ("received", "Received", "Sample in lab, test not started"),
    ("testing", "In testing", "Analysis running"),
    ("report_due", "Report due", "Test done, report to upload"),
    ("ready", "Report ready", "Uploaded in the last 7 days"),
]


def pipeline_stage(job) -> str:
    if job.status == S.PENDING:
        return "awaiting" if not job.sample.received_at else "received"
    if job.status in (S.IN_TESTING, S.ON_HOLD):
        return "testing"
    if job.status == S.COMPLETED:
        return "report_due"
    return "ready"


def live_pipeline(counts, per_stage=6):
    """Tests flowing through the lab, grouped by stage, for the dashboard's live pipeline."""
    since = timezone.now() - timezone.timedelta(days=7)
    jobs = (TestJob.objects.filter(is_deleted=False)
            .filter(Q(status__in=TestJob.OPEN_STATUSES) | Q(status=S.REPORT_UPLOADED, report_uploaded_at__gte=since))
            .select_related("sample__request").order_by("due_date", "job_code"))
    groups = {key: [] for key, _l, _h in PIPELINE}
    for job in jobs:
        groups[pipeline_stage(job)].append(job)
    groups["ready"].sort(key=lambda j: j.report_uploaded_at, reverse=True)
    totals = {"awaiting": counts["awaiting_sample"], "received": counts["pending"], "testing": counts["in_testing"],
              "report_due": counts["completed"], "ready": len(groups["ready"])}
    stages = []
    for i, (key, label, hint) in enumerate(PIPELINE):
        items = groups[key]
        on_hold = sum(1 for j in items if j.status == S.ON_HOLD)
        stages.append({"key": key, "index": i + 1, "label": label, "hint": hint, "count": totals[key],
                       "jobs": items[:per_stage], "more": max(len(items) - per_stage, 0), "on_hold": on_hold,
                       "overdue": sum(1 for j in items if j.is_overdue)})
    return stages
