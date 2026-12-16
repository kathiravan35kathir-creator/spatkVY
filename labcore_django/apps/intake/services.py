"""Form links and sample submission. Used by the admin site and the public portal form."""
import secrets
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core import audit
from apps.core.models import AuditLog, CompanyProfile, NumberSeries
from apps.files.services import save_upload
from apps.portal import rls

from .models import FormLink, Sample, SampleRequest, hash_token


class LinkUnavailable(Exception):
    def __init__(self, reason: str, status: int = 410):
        super().__init__(reason)
        self.reason, self.status = reason, status


def period_code(when=None) -> str:
    when = timezone.localtime(when or timezone.now())
    return when.strftime("%y%m")


def form_url(raw_token: str) -> str:
    # Built by hand: this runs on the admin site, whose URL config has no portal routes.
    return f"{settings.PORTAL_BASE_URL}/f/{raw_token}/"


@transaction.atomic
def create_form_link(*, customer, contact, test_types, user, hours=None, allow_add_forms=True, send=True, source="link"):
    """Create a link and (optionally) send it. Returns (link, raw_token). The raw token is never stored."""
    hours = hours or CompanyProfile.get().form_link_hours
    raw = secrets.token_urlsafe(32)
    link = FormLink.objects.create(
        customer=customer, contact=contact, customer_name=customer.party_name, contact_name=contact.name,
        mobile=contact.mobile, email=contact.email, token_hash=hash_token(raw), allow_add_forms=allow_add_forms,
        expires_at=timezone.now() + timedelta(hours=hours), source=source, created_by=user, updated_by=user,
    )
    link.test_types.set(test_types)
    if send:
        from apps.notify import service as notify
        notify.send("form_link", mobile=contact.mobile, email=contact.email, customer=customer, related=link, context={
            "name": contact.name, "url": form_url(raw),
            "expires": timezone.localtime(link.expires_at).strftime("%d %b %Y %I:%M %p"),
            "tests": ", ".join(t.name for t in test_types),
        })
    return link, raw


def revoke(link: FormLink, user):
    if link.status in (FormLink.Status.SENT, FormLink.Status.OPENED):
        link.status, link.revoked_at, link.updated_by = FormLink.Status.REVOKED, timezone.now(), user
        link.save(update_fields=["status", "revoked_at", "updated_by", "updated_at"])


def resolve(raw_token: str, *, for_update=False) -> FormLink:
    """Find a usable link by raw token, inside the current transaction (sets the RLS token context)."""
    if not raw_token or len(raw_token) > 100:
        raise LinkUnavailable("This link is not valid.", 404)
    token_hash = hash_token(raw_token)
    rls.set_form_token(token_hash)
    qs = FormLink.objects.filter(token_hash=token_hash)
    if for_update:
        qs = qs.select_for_update()
    link = qs.first()
    if link is None:
        raise LinkUnavailable("This link is not valid.", 404)
    if link.status == FormLink.Status.SUBMITTED:
        raise LinkUnavailable("This form has already been submitted. Please ask the lab for a new link to send more samples.")
    if link.status == FormLink.Status.REVOKED:
        raise LinkUnavailable("This link was cancelled by the lab.")
    if link.expires_at <= timezone.now() or link.status == FormLink.Status.EXPIRED:
        raise LinkUnavailable("This link has expired. Please ask the lab to send a new one.")
    rls.set_customer(link.customer_id)
    return link


def mark_opened(link: FormLink):
    if link.status == FormLink.Status.SENT:
        link.status, link.opened_at = FormLink.Status.OPENED, timezone.now()
        link.save(update_fields=["status", "opened_at", "updated_at"])


@dataclass
class TestEntry:
    version: object          # TestTypeVersion
    data: dict               # JSON-safe values
    files: dict = field(default_factory=dict)  # field key -> UploadedFile


@dataclass
class MaterialEntry:
    material: str
    description: str = ""
    quantity: str = ""
    nature: str = ""
    elements_present: str = ""
    safety_info: str = ""
    tests: list[TestEntry] = field(default_factory=list)


APPLICANT_KEYS = ("applicant_category", "designation", "department", "institute", "whatsapp", "billing_address")


def submit(link: FormLink, materials: list[MaterialEntry], *, reference="", notes="", user=None,
           applicant=None, payment_reference="", payment_amount=None, payment_slip=None) -> SampleRequest:
    """Turn a filled form link into a request, samples and test jobs. Single use: the link dies here."""
    with transaction.atomic():
        link = FormLink.objects.select_for_update().get(pk=link.pk)
        if not link.is_usable:
            raise LinkUnavailable("This form has already been submitted or has expired.")
        now = timezone.now()
        period = period_code(now)
        prefix = CompanyProfile.get().sample_prefix
        # Saved first: the portal's database role may INSERT requests but not UPDATE them.
        slip = save_upload(payment_slip, customer_id=link.customer_id, user=user, via="form_link",
                           allowed_ext=["pdf", "jpg", "jpeg", "png"], max_mb=5) if payment_slip else None
        request = SampleRequest.objects.create(
            customer_id=link.customer_id, form_link=link, request_no=f"REQ-{period}-{NumberSeries.take('request', period):04d}",
            customer_name=link.customer_name, contact_name=link.contact_name, mobile=link.mobile, email=link.email,
            customer_reference=reference[:120], notes=notes[:2000], submitted_at=now, created_by=user,
            payment_reference=payment_reference[:60], payment_amount=payment_amount, payment_slip=slip,
            **{k: str((applicant or {}).get(k) or "") for k in APPLICANT_KEYS},
        )
        _create_samples(request, materials, user=user, period=period, prefix=prefix, via="form_link", note="Requested by customer")
        link.status, link.submitted_at = FormLink.Status.SUBMITTED, now
        link.save(update_fields=["status", "submitted_at", "updated_at"])
        audit.record(AuditLog.Action.FORM_SUBMIT, request, changes={"samples": len(materials), "tests": sum(len(m.tests) for m in materials)})
    return request


def _create_samples(request, materials, *, user, period, prefix, via, note):
    """Samples (each with its own Sample ID) and one test job per requested test, for a new request."""
    from apps.lab.models import TestJob, TestJobStatusLog
    samples = []
    for material in materials:
        sample = Sample.objects.create(
            customer_id=request.customer_id, request=request, material=material.material[:150],
            description=material.description[:2000], quantity=material.quantity[:60], nature=material.nature[:10],
            elements_present=material.elements_present[:200], safety_info=material.safety_info[:1000],
            sample_code=f"{prefix}-{period}-{NumberSeries.take('sample', period):04d}", created_by=user,
        )
        for index, test in enumerate(material.tests, start=1):
            data = dict(test.data)
            for key, upload in test.files.items():
                stored = save_upload(upload, customer_id=request.customer_id, user=user, via=via)
                data[key] = {"file_id": str(stored.pk), "name": stored.original_name}
            job = TestJob.objects.create(
                customer_id=request.customer_id, sample=sample, test_type_id=test.version.test_type_id,
                test_type_version=test.version.version, test_name=test.version.name,
                fields_snapshot=test.version.fields, intake_data=data, job_code=f"{sample.sample_code}-T{index}",
                created_by=user,
            )
            TestJobStatusLog.objects.create(job=job, customer_id=request.customer_id, old_status="", new_status=job.status,
                                            changed_by=user, note=note)
        samples.append(sample)
    return samples


def record_inward(*, customer, contact, materials: list[MaterialEntry], user, reference="", notes="", condition="", location="") -> SampleRequest:
    """Reception: a parcel that arrived at the lab. Creates the request, samples and tests, and marks every sample received
    at once so the testers see it straight away. Nothing is sent to the customer."""
    if not materials or any(not m.tests for m in materials):
        raise ValueError("Every sample needs at least one test.")
    with transaction.atomic():
        now = timezone.now()
        period = period_code(now)
        prefix = CompanyProfile.get().sample_prefix
        request = SampleRequest.objects.create(
            customer_id=customer.pk, form_link=None, request_no=f"REQ-{period}-{NumberSeries.take('request', period):04d}",
            customer_name=customer.party_name, contact_name=contact.name, mobile=contact.mobile, email=contact.email,
            customer_reference=reference[:120], notes=notes[:2000], submitted_at=now, created_by=user, updated_by=user,
        )
        name = user.get_full_name() or user.username
        samples = _create_samples(request, materials, user=user, period=period, prefix=prefix, via="staff",
                                  note=f"Entered at reception by {name}")
        for sample in samples:
            receive_sample(sample, user, condition=condition, location=location)
        audit.record(AuditLog.Action.CREATE, request, changes={"inward": True, "samples": len(materials), "tests": sum(len(m.tests) for m in materials)})
    return request


@transaction.atomic
def receive_sample(sample: Sample, user, condition="", location=""):
    """Physical receipt at the lab: starts each test's turnaround clock."""
    from apps.lab.models import TestJob
    sample = Sample.objects.select_for_update().get(pk=sample.pk)
    if sample.received_at:
        return sample
    sample.received_at, sample.received_by = timezone.now(), user
    sample.condition_on_receipt, sample.storage_location, sample.updated_by = condition[:200], location[:80], user
    sample.save()
    received_date = timezone.localdate(sample.received_at)
    for job in TestJob.objects.filter(sample=sample).select_related("test_type"):
        job.due_date = received_date + timedelta(days=job.test_type.turnaround_days)
        job.save(update_fields=["due_date", "updated_at"])
    sample.request.refresh_status()
    return sample
