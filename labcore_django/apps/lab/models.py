import uuid

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from apps.core.models import CustomerOwnedModel


class TestJob(CustomerOwnedModel):
    """One test on one sample. Status only changes through services.change_status()."""
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        IN_TESTING = "in_testing", "In Progress"
        ON_HOLD = "on_hold", "On Hold"
        COMPLETED = "completed", "Completed"
        REPORT_UPLOADED = "report_uploaded", "Report Ready"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    class Priority(models.TextChoices):
        NORMAL = "normal", "Normal"
        URGENT = "urgent", "Urgent"

    OPEN_STATUSES = (Status.PENDING, Status.IN_TESTING, Status.ON_HOLD, Status.COMPLETED)
    CLOSED_WITHOUT_REPORT = (Status.REJECTED, Status.CANCELLED)

    job_code = models.CharField(max_length=30, unique=True)
    sample = models.ForeignKey("intake.Sample", on_delete=models.PROTECT, related_name="jobs")
    test_type = models.ForeignKey("forms_builder.TestType", on_delete=models.PROTECT, related_name="jobs")
    test_type_version = models.PositiveIntegerField()
    test_name = models.CharField(max_length=150)
    fields_snapshot = models.JSONField(help_text="Field definitions this job was filled against")
    intake_data = models.JSONField(default=dict)
    result_data = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    priority = models.CharField(max_length=8, choices=Priority.choices, default=Priority.NORMAL, db_index=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="assigned_jobs")
    due_date = models.DateField(null=True, blank=True, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    report_uploaded_at = models.DateTimeField(null=True, blank=True)
    report_file = models.ForeignKey("files.StoredFile", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    lab_notes = models.TextField(blank=True)

    class Meta:
        ordering = ["due_date", "job_code"]
        permissions = [
            ("start_test", "Can start and complete tests"),
            ("enter_results", "Can enter test results"),
            ("upload_report", "Can upload test reports"),
            ("cancel_testjob", "Can cancel test jobs"),
            ("reject_testjob", "Can put tests on hold or reject them"),
            ("take_testjob", "Can take tests to work on"),
            ("assign_testjob", "Can assign tests to staff"),
        ]
        indexes = [models.Index(fields=["status", "due_date"])]

    def __str__(self):
        return f"{self.job_code} {self.test_name}"

    def get_absolute_url(self):
        return reverse("lab:job", args=[self.pk])

    @property
    def is_overdue(self):
        return bool(self.due_date and self.status in self.OPEN_STATUSES and self.due_date < timezone.localdate())

    def specs(self, audience):
        return [f for f in self.fields_snapshot if f["audience"] == audience]


class TestJobStatusLog(models.Model):
    """Append-only history of every status change: who, when, old → new."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(TestJob, on_delete=models.PROTECT, related_name="status_logs")
    customer = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    old_status = models.CharField(max_length=16, blank=True)
    new_status = models.CharField(max_length=16)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now, db_index=True)
    note = models.CharField(max_length=500, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["changed_at"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise RuntimeError("Status history is append-only")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("Status history is append-only")

    @property
    def old_label(self):
        return TestJob.Status(self.old_status).label if self.old_status else "—"

    @property
    def new_label(self):
        return TestJob.Status(self.new_status).label


class TestJobAttachment(CustomerOwnedModel):
    class Kind(models.TextChoices):
        RAW = "raw_data", "Raw data / result file"
        PHOTO = "photo", "Photo"
        REPORT = "report", "Final report"

    job = models.ForeignKey(TestJob, on_delete=models.PROTECT, related_name="attachments")
    file = models.ForeignKey("files.StoredFile", on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.RAW)
    visible_to_customer = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.file}"
