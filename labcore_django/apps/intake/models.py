import hashlib

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from apps.core.models import CustomerOwnedModel


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


class FormLink(CustomerOwnedModel):
    """A one-time link that lets a customer fill sample forms without logging in.

    Only the SHA-256 of the token is stored. The link dies when submitted, expired or revoked.
    """
    class Status(models.TextChoices):
        SENT = "sent", "Sent"
        OPENED = "opened", "Opened"
        SUBMITTED = "submitted", "Submitted"
        EXPIRED = "expired", "Expired"
        REVOKED = "revoked", "Revoked"

    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    contact = models.ForeignKey("parties.Contact", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    customer_name = models.CharField(max_length=180, help_text="Snapshot shown on the form")
    contact_name = models.CharField(max_length=120)
    mobile = models.CharField(max_length=10)
    email = models.EmailField(blank=True)
    test_types = models.ManyToManyField("forms_builder.TestType", related_name="+")
    allow_add_forms = models.BooleanField(default=True, help_text="Customer may add other test types")
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SENT, db_index=True)
    opened_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    source = models.CharField(max_length=10, default="link")  # link | staff (filled at the counter)

    class Meta:
        ordering = ["-created_at"]
        permissions = [("revoke_formlink", "Can revoke form links")]

    def __str__(self):
        return f"Form link for {self.contact_name} ({self.get_status_display()})"

    @property
    def is_usable(self):
        return self.status in (self.Status.SENT, self.Status.OPENED) and self.expires_at > timezone.now()

    @property
    def display_status(self):
        if self.status in (self.Status.SENT, self.Status.OPENED) and self.expires_at <= timezone.now():
            return self.Status.EXPIRED.label
        return self.get_status_display()


class SampleRequest(CustomerOwnedModel):
    """One submission of a form link: the customer's materials and the tests wanted on each."""
    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Awaiting sample"
        PARTLY_RECEIVED = "partly_received", "Partly received"
        RECEIVED = "received", "Received"
        CLOSED = "closed", "Closed"

    request_no = models.CharField(max_length=24, unique=True)
    form_link = models.OneToOneField(FormLink, null=True, blank=True, on_delete=models.PROTECT, related_name="sample_request")
    customer_name = models.CharField(max_length=180)
    contact_name = models.CharField(max_length=120)
    mobile = models.CharField(max_length=10)
    email = models.EmailField(blank=True)
    submitted_at = models.DateTimeField(default=timezone.now, db_index=True)
    customer_reference = models.CharField(max_length=120, blank=True, help_text="Customer's PO / project reference")
    # Applicant details, as on SparkVy's registration form (snapshot at submission).
    applicant_category = models.CharField(max_length=10, choices=[("academy", "Academy"), ("industry", "Industry")], blank=True)
    designation = models.CharField(max_length=120, blank=True)
    department = models.CharField("Department / school", max_length=150, blank=True)
    institute = models.CharField("Institute / industry", max_length=180, blank=True)
    whatsapp = models.CharField("WhatsApp no.", max_length=10, blank=True)
    billing_address = models.TextField(blank=True)
    # Pay-before-test: what the customer says they paid. Accounts verifies it in billing.
    payment_reference = models.CharField("Transaction no.", max_length=60, blank=True)
    payment_amount = models.DecimalField("Amount paid (Rs)", max_digits=12, decimal_places=2, null=True, blank=True)
    payment_slip = models.ForeignKey("files.StoredFile", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SUBMITTED, db_index=True)

    class Meta:
        ordering = ["-submitted_at"]
        permissions = [("record_inward", "Can enter arriving samples at reception")]

    def __str__(self):
        return self.request_no

    def get_absolute_url(self):
        return reverse("intake:request_detail", args=[self.pk])

    def refresh_status(self):
        samples = list(self.samples.all())
        received = sum(1 for s in samples if s.received_at)
        status = self.Status.SUBMITTED if received == 0 else self.Status.RECEIVED if received == len(samples) else self.Status.PARTLY_RECEIVED
        if status != self.status and self.status != self.Status.CLOSED:
            self.status = status
            self.save(update_fields=["status", "updated_at"])


class Sample(CustomerOwnedModel):
    """One physical material. Gets a Sample ID and a QR label; holds one test job per test."""
    sample_code = models.CharField(max_length=24, unique=True)
    request = models.ForeignKey(SampleRequest, on_delete=models.PROTECT, related_name="samples")
    material = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    quantity = models.CharField(max_length=60, blank=True)
    nature = models.CharField("Nature of sample", max_length=10, blank=True,
                              choices=[("powder", "Powder"), ("film", "Film"), ("liquid", "Liquid"), ("pellet", "Pellet"), ("other", "Other")])
    elements_present = models.CharField("Elements present", max_length=200, blank=True, help_text="e.g. Mg, Ti, S")
    safety_info = models.TextField("Safety information", blank=True, help_text="Toxic, flammable, air/moisture sensitive, storage needs")
    received_at = models.DateTimeField(null=True, blank=True, db_index=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    condition_on_receipt = models.CharField(max_length=200, blank=True)
    storage_location = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ["sample_code"]
        permissions = [("receive_sample", "Can mark samples as received")]

    def __str__(self):
        return self.sample_code

    def get_absolute_url(self):
        return reverse("lab:sample", args=[self.sample_code])
