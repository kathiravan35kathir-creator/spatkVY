"""Customer isolation suite: customer A must never reach customer B's samples, jobs, files or links.

Two independent layers are tested:
  1. Application layer – the portal takes the customer only from the server-side session.
  2. Database layer – PostgreSQL Row Level Security on role app_portal, tested with the
     application's own filters bypassed (raw ORM queries with no customer filter).

Phase 3 adds portal pages for samples, reports and invoices; their ID-swap tests extend this file.
"""
import re
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.test import TestCase, override_settings

from apps.accounts.roles import LAB_STAFF
from apps.core import factories
from apps.core.testing import login_verified, make_staff
from apps.files import services as files
from apps.files.models import StoredFile
from apps.intake import services as intake
from apps.intake.models import FormLink, Sample, SampleRequest, hash_token
from apps.lab import services as lab
from apps.lab.models import TestJob, TestJobAttachment, TestJobStatusLog
from apps.notify.models import MessageLog

from . import rls
from .middleware import SESSION_CUSTOMER_KEY

PORTAL = override_settings(ROOT_URLCONF="config.urls_portal", MIDDLEWARE=settings.PORTAL_MIDDLEWARE)
CUSTOMER_MODELS = [SampleRequest, Sample, TestJob, TestJobStatusLog, TestJobAttachment, StoredFile, MessageLog]


@contextmanager
def as_portal(customer_id=None, token_hash=""):
    """Run queries exactly as the portal process does: role app_portal + transaction-local context."""
    with transaction.atomic():
        rls.enter_portal_role()
        rls.set_customer(customer_id)
        rls.set_form_token(token_hash)
        try:
            yield
        finally:
            rls.reset()


def build_customer(name, mobile, tech, t):
    party, contact = factories.customer(name, mobile, f"{mobile}@example.com")
    link, raw = intake.create_form_link(customer=party, contact=contact, test_types=[t], user=tech, send=False)
    from django.core.files.uploadedfile import SimpleUploadedFile
    entry = intake.TestEntry(t.latest_version(), {"grade": "M20", "cubes": "3"},
                             files={"photo": SimpleUploadedFile("site.png", factories.PNG_BYTES, content_type="image/png")})
    request = intake.submit(link, [intake.MaterialEntry(f"{name} cubes", tests=[entry])])
    sample = request.samples.get()
    intake.receive_sample(sample, tech)
    job = sample.jobs.get()
    lab.change_status(job, TestJob.Status.IN_TESTING, tech)
    lab.save_results(job, tech, {"strength": "30"}, {})
    lab.change_status(job, TestJob.Status.COMPLETED, tech)
    lab.change_status(job, TestJob.Status.REPORT_UPLOADED, tech, report_upload=factories.pdf(f"{name}.pdf"))
    MessageLog.objects.create(customer=party, channel="email", template_key="report_ready", to_address=contact.email)
    job.refresh_from_db()
    return {"party": party, "request": request, "sample": sample, "job": job, "report": job.report_file, "raw": raw}


class IsolationBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        if connection.vendor != "postgresql":
            raise AssertionError("The isolation suite must run on PostgreSQL (Row Level Security).")
        cls.tech = make_staff(LAB_STAFF, "tech")
        cls.t = factories.test_type()
        cls.a = build_customer("Alpha", "9876500011", cls.tech, cls.t)
        cls.b = build_customer("Beta", "9876500022", cls.tech, cls.t)


class RowLevelSecurityTests(IsolationBase):
    def test_portal_role_sees_only_its_customer_rows(self):
        for model in CUSTOMER_MODELS:
            with self.subTest(model=model.__name__):
                with as_portal(self.a["party"].pk):
                    owners = set(model.objects.values_list("customer_id", flat=True))
                self.assertEqual(owners, {self.a["party"].pk})

    def test_no_customer_in_context_means_no_rows(self):
        with as_portal(None):
            for model in CUSTOMER_MODELS + [FormLink]:
                with self.subTest(model=model.__name__):
                    self.assertEqual(model.objects.count(), 0)

    def test_fetch_by_id_of_other_customer_returns_nothing(self):
        with as_portal(self.a["party"].pk):
            self.assertFalse(Sample.objects.filter(pk=self.b["sample"].pk).exists())
            self.assertFalse(TestJob.objects.filter(job_code=self.b["job"].job_code).exists())
            self.assertFalse(StoredFile.objects.filter(pk=self.b["report"].pk).exists())

    def test_cannot_insert_rows_for_another_customer(self):
        with as_portal(self.a["party"].pk):
            with self.assertRaises(DatabaseError):
                with transaction.atomic():
                    Sample.objects.create(customer=self.b["party"], request=self.b["request"], material="forged", sample_code="FORGED-1")

    def test_cannot_update_or_delete_customer_rows(self):
        with as_portal(self.a["party"].pk):
            with self.assertRaises(DatabaseError):
                with transaction.atomic():
                    TestJob.objects.filter(pk=self.a["job"].pk).update(status="pending")
            with self.assertRaises(DatabaseError):
                with transaction.atomic():
                    StoredFile.objects.filter(pk=self.a["report"].pk).delete()

    def test_staff_and_master_tables_not_readable_by_portal_role(self):
        for table in ("parties_party", "parties_contact", "auth_user", "core_auditlog", "otp_totp_totpdevice", "items_item"):
            with self.subTest(table=table):
                with as_portal(self.a["party"].pk):
                    with self.assertRaises(DatabaseError):
                        with transaction.atomic(), connection.cursor() as cursor:
                            cursor.execute(f"SELECT * FROM {table} LIMIT 1")

    def test_form_link_visible_only_with_its_own_token(self):
        with as_portal(None, hash_token(self.a["raw"])):
            self.assertEqual(list(FormLink.objects.values_list("customer_id", flat=True)), [self.a["party"].pk])
        with as_portal(self.a["party"].pk):  # customer context alone does not expose links
            self.assertEqual(FormLink.objects.count(), 0)


@PORTAL
class PortalFileAccessTests(IsolationBase):
    def portal_session(self, customer):
        session = self.client.session
        session[SESSION_CUSTOMER_KEY] = str(customer["party"].pk)
        session.save()

    def signed(self, stored):
        return files.signed_url(stored)

    def test_owner_can_download_own_report(self):
        self.portal_session(self.a)
        response = self.client.get(self.signed(self.a["report"]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content)[:5], b"%PDF-")

    def test_other_customers_signed_url_is_refused(self):
        self.portal_session(self.a)
        self.assertEqual(self.client.get(self.signed(self.b["report"])).status_code, 404)

    def test_customer_id_in_query_or_body_is_ignored(self):
        self.portal_session(self.a)
        url = self.signed(self.b["report"])
        self.assertEqual(self.client.get(url, {"customer_id": str(self.b["party"].pk), SESSION_CUSTOMER_KEY: str(self.b["party"].pk)}).status_code, 404)

    def test_without_session_even_a_valid_signed_url_is_refused(self):
        self.assertEqual(self.client.get(self.signed(self.a["report"])).status_code, 404)

    def test_tampered_and_expired_tokens_refused(self):
        self.portal_session(self.a)
        url = self.signed(self.a["report"])
        self.assertEqual(self.client.get(url[:-3] + "xyz/").status_code, 404)
        with self.settings(SIGNED_URL_TTL_SECONDS=-1):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_form_link_of_a_cannot_read_b_data(self):
        party, contact = factories.customer("Gamma", "9876500033")
        link, raw = intake.create_form_link(customer=self.a["party"], contact=self.a["party"].contacts.first(), test_types=[self.t], user=self.tech, send=False)
        response = self.client.get(f"/f/{raw}/")
        self.assertNotContains(response, "Beta")
        self.assertNotContains(response, self.b["sample"].sample_code)

    def test_submission_ignores_forged_customer_fields(self):
        link, raw = intake.create_form_link(customer=self.a["party"], contact=self.a["party"].contacts.first(), test_types=[self.t], user=self.tech, send=False)
        payload = {"material_index": ["0"], "m0-material": "Forged", "m0-test_index": ["0"], "m0t0-test_type": str(self.t.pk),
                   "m0t0-grade": "M20", "m0t0-cubes": "1", "customer_id": str(self.b["party"].pk), "customer": str(self.b["party"].pk),
                   "m0-nature": "powder", "applicant_category": "industry", "institute": "Forged Inc", "billing_address": "x"}
        self.assertEqual(self.client.post(f"/f/{raw}/", payload).status_code, 302)
        sample = Sample.objects.get(material="Forged")
        self.assertEqual(sample.customer_id, self.a["party"].pk)


class StaffFileAccessTests(IsolationBase):
    def test_staff_download_is_role_checked_and_short_lived(self):
        url = f"/files/{self.a['report'].pk}/download/"
        self.assertEqual(self.client.get(url).status_code, 302)  # anonymous -> login
        login_verified(self.client, self.tech)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/files/signed/", response["Location"])
        self.assertEqual(self.client.get(response["Location"]).status_code, 200)


class CodeRuleTests(TestCase):
    """Portal code must never take the customer from the URL, query string or body."""
    FILES = ["apps/portal/views.py", "apps/portal/middleware.py", "apps/intake/public_views.py", "apps/intake/public_forms.py", "apps/files/views.py", "apps/billing/public_views.py"]
    PATTERN = re.compile(r"request\.(GET|POST|data)\b[^\n]*customer|kwargs\[[\"']customer", re.IGNORECASE)

    def test_no_customer_from_request_parameters(self):
        base = Path(settings.BASE_DIR)
        for name in self.FILES:
            with self.subTest(file=name):
                self.assertIsNone(self.PATTERN.search((base / name).read_text(encoding="utf-8")))
