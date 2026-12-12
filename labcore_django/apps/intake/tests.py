from datetime import timedelta

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import ACCOUNTS, LAB_STAFF, OWNER
from apps.core import factories
from apps.core.models import AuditLog
from apps.core.testing import login_verified, make_staff
from apps.lab.models import TestJob
from apps.notify.models import MessageLog
from apps.parties.models import Contact, Party

from . import services
from .models import FormLink, Sample, SampleRequest, hash_token

PORTAL = override_settings(ROOT_URLCONF="config.urls_portal", MIDDLEWARE=settings.PORTAL_MIDDLEWARE)


def post_data(type_ids_by_material, material_names=None, **extra):
    """Build the public form POST: [[type_id, ...], [type_id, ...]] -> one material per list."""
    data = {"customer_reference": "PO-77", "notes": "", "applicant_category": "academy", "institute": "PSG College",
            "billing_address": "Peelamedu, Coimbatore 641004", "designation": "Research scholar", "department": "Physics"}
    material_index, tests = [], {}
    for i, type_ids in enumerate(type_ids_by_material):
        material_index.append(str(i))
        data[f"m{i}-material"] = (material_names or [f"Material {i}"] * 10)[i]
        data[f"m{i}-quantity"] = "3 nos"
        data[f"m{i}-nature"] = "powder"
        data[f"m{i}-safety_info"] = "None"
        tests[f"m{i}-test_index"] = [str(j) for j in range(len(type_ids))]
        for j, type_id in enumerate(type_ids):
            data[f"m{i}t{j}-test_type"] = str(type_id)
            data[f"m{i}t{j}-grade"] = "M20"
            data[f"m{i}t{j}-cubes"] = "3"
    data.update(extra)
    return data, material_index, tests


def as_multivalue(data, material_index, tests):
    payload = dict(data)
    payload["material_index"] = material_index
    payload.update(tests)
    return payload


class SendLinkTests(TestCase):
    def setUp(self):
        self.t = factories.test_type()
        self.user = make_staff(ACCOUNTS, "acc")
        login_verified(self.client, self.user)

    def test_send_creates_customer_contact_link_and_messages(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("intake:send"), {"customer_name": "New Infra", "contact_name": "Ravi", "mobile": "+91 98765 43210",
                                                                 "email": "ravi@newinfra.example", "test_types": [self.t.pk], "allow_add_forms": "on", "hours": 24, "action": "send"})
        self.assertRedirects(response, reverse("intake:links"), fetch_redirect_response=False)
        party = Party.objects.get(party_name="New Infra")
        self.assertEqual(Contact.objects.get(customer=party).mobile, "9876543210")
        link = FormLink.objects.get(customer=party)
        self.assertEqual(len(link.token_hash), 64)
        self.assertAlmostEqual((link.expires_at - timezone.now()).total_seconds(), 24 * 3600, delta=60)
        channels = set(MessageLog.objects.filter(related_id=str(link.pk)).values_list("channel", flat=True))
        self.assertEqual(channels, {"whatsapp", "email"})
        log = MessageLog.objects.get(related_id=str(link.pk), channel="whatsapp")
        self.assertEqual(log.status, "sent")
        self.assertEqual(log.to_address, "+919876543210")
        self.assertNotIn(link.token_hash, log.context["url"])  # the URL carries the raw token, the DB only its hash

    def test_invalid_mobile_rejected(self):
        response = self.client.post(reverse("intake:send"), {"customer_name": "X", "contact_name": "Y", "mobile": "12345", "test_types": [self.t.pk], "hours": 24})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(FormLink.objects.exists())

    def test_fill_here_does_not_send(self):
        response = self.client.post(reverse("intake:send"), {"customer_name": "Walk In", "contact_name": "Z", "mobile": "9876500009", "test_types": [self.t.pk], "hours": 2, "action": "fill_here"})
        self.assertContains(response, "/f/")
        self.assertFalse(MessageLog.objects.exists())

    def test_whatsapp_failure_falls_back_to_sms(self):
        from apps.notify.providers import registry
        from apps.notify.providers.base import SendResult

        class Broken:
            name = "broken"
            def send_template(self, *a):
                return SendResult(ok=False, error="template not approved", retryable=False)
        original = registry.WHATSAPP["console"]
        registry.WHATSAPP["console"] = Broken
        try:
            party, contact = factories.customer()
            with self.captureOnCommitCallbacks(execute=True):
                link, _ = services.create_form_link(customer=party, contact=contact, test_types=[self.t], user=self.user)
        finally:
            registry.WHATSAPP["console"] = original
        self.assertEqual(MessageLog.objects.get(related_id=str(link.pk), channel="whatsapp").status, "failed")
        self.assertEqual(MessageLog.objects.get(related_id=str(link.pk), channel="sms").status, "sent")


@PORTAL
class PublicFormTests(TestCase):
    def setUp(self):
        self.t1 = factories.test_type("CUBE", "Cube strength")
        self.t2 = factories.test_type("FLEX", "Flexural strength")
        self.party, self.contact = factories.customer()
        self.owner = make_staff(OWNER, "boss")
        self.link, self.raw = services.create_form_link(customer=self.party, contact=self.contact, test_types=[self.t1], user=self.owner, send=False)
        self.url = f"/f/{self.raw}/"

    def submit(self, materials, **extra):
        data, idx, tests = post_data(materials, **extra)
        return self.client.post(self.url, as_multivalue(data, idx, tests))

    def test_form_opens_without_login_and_marks_opened(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Sample analysis request")
        self.assertContains(response, "Cube strength")
        self.assertEqual(response["Referrer-Policy"], "same-origin")
        self.link.refresh_from_db()
        self.assertEqual(self.link.status, FormLink.Status.OPENED)

    def test_submission_passes_csrf_with_browser_origin(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        page = client.get(self.url)
        from django.conf import settings
        token = client.cookies[settings.CSRF_COOKIE_NAME].value
        data, idx, tests = post_data([[self.t1.pk]])
        payload = as_multivalue(data, idx, tests)
        payload["csrfmiddlewaretoken"] = token
        response = client.post(self.url, payload, HTTP_ORIGIN="http://testserver")
        self.assertEqual(response.status_code, 302)

    def test_submission_groups_tests_by_material(self):
        response = self.submit([[self.t1.pk, self.t2.pk], [self.t1.pk]], material_names=["M25 cubes", "Beam"])
        self.assertRedirects(response, "/f/done/", fetch_redirect_response=False)
        request = SampleRequest.objects.get()
        samples = list(request.samples.order_by("sample_code"))
        self.assertEqual(len(samples), 2)
        self.assertEqual([j.test_name for j in samples[0].jobs.order_by("job_code")], ["Cube strength", "Flexural strength"])
        self.assertRegex(samples[0].sample_code, r"^SVY-\d{4}-0001$")
        self.assertEqual(samples[0].jobs.order_by("job_code").first().job_code, samples[0].sample_code + "-T1")
        job = samples[0].jobs.first()
        self.assertEqual(job.intake_data["grade"], "M20")
        self.assertEqual(job.test_type_version, 1)
        self.assertEqual(job.status, TestJob.Status.PENDING)
        self.assertEqual(job.customer_id, self.party.pk)
        self.assertTrue(job.status_logs.exists())
        self.assertContains(self.client.get("/f/done/"), request.request_no)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.FORM_SUBMIT).exists())

    def test_applicant_sample_and_payment_details_are_saved(self):
        data, idx, tests = post_data([[self.t1.pk]], payment_reference="UPI-123456", payment_amount="1180")
        data["m0-elements_present"] = "Zn, O"
        payload = as_multivalue(data, idx, tests)
        payload["payment_slip"] = SimpleUploadedFile("slip.png", factories.PNG_BYTES, content_type="image/png")
        self.assertEqual(self.client.post(self.url, payload).status_code, 302)
        request = SampleRequest.objects.get()
        self.assertEqual((request.applicant_category, request.institute, request.department), ("academy", "PSG College", "Physics"))
        self.assertEqual((request.payment_reference, str(request.payment_amount)), ("UPI-123456", "1180.00"))
        self.assertEqual(request.payment_slip.customer_id, self.party.pk)
        sample = request.samples.get()
        self.assertEqual((sample.nature, sample.elements_present, sample.safety_info), ("powder", "Zn, O", "None"))

    def test_payment_slip_needs_a_transaction_number(self):
        data, idx, tests = post_data([[self.t1.pk]])
        payload = as_multivalue(data, idx, tests)
        payload["payment_slip"] = SimpleUploadedFile("slip.png", factories.PNG_BYTES, content_type="image/png")
        response = self.client.post(self.url, payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter the transaction number")
        self.assertFalse(SampleRequest.objects.exists())

    def test_fake_payment_slip_is_rejected(self):
        data, idx, tests = post_data([[self.t1.pk]], payment_reference="UPI-1")
        payload = as_multivalue(data, idx, tests)
        payload["payment_slip"] = SimpleUploadedFile("slip.pdf", b"MZ not a pdf", content_type="application/pdf")
        response = self.client.post(self.url, payload)
        self.assertContains(response, "does not match its type")
        self.assertFalse(SampleRequest.objects.exists())

    def test_sample_nature_and_category_are_required(self):
        data, idx, tests = post_data([[self.t1.pk]], applicant_category="")
        data.pop("m0-nature")
        response = self.client.post(self.url, as_multivalue(data, idx, tests))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(SampleRequest.objects.exists())

    def test_file_field_is_stored_privately_for_the_customer(self):
        data, idx, tests = post_data([[self.t1.pk]])
        payload = as_multivalue(data, idx, tests)
        payload["m0t0-photo"] = SimpleUploadedFile("site.png", factories.PNG_BYTES, content_type="image/png")
        self.client.post(self.url, payload)
        job = TestJob.objects.get()
        from apps.files.models import StoredFile
        stored = StoredFile.objects.get(pk=job.intake_data["photo"]["file_id"])
        self.assertEqual(stored.customer_id, self.party.pk)
        self.assertEqual(stored.uploaded_via, "form_link")

    def test_link_is_single_use(self):
        self.submit([[self.t1.pk]])
        again = self.submit([[self.t1.pk]])
        self.assertEqual(again.status_code, 410)
        self.assertEqual(SampleRequest.objects.count(), 1)
        self.assertEqual(self.client.get(self.url).status_code, 410)

    def test_expired_revoked_and_unknown_links(self):
        FormLink.objects.filter(pk=self.link.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.client.get(self.url).status_code, 410)
        FormLink.objects.filter(pk=self.link.pk).update(expires_at=timezone.now() + timedelta(hours=1), status=FormLink.Status.REVOKED)
        self.assertEqual(self.client.get(self.url).status_code, 410)
        self.assertEqual(self.client.get("/f/not-a-real-token/").status_code, 404)

    def test_validation_errors_keep_link_usable(self):
        data, idx, tests = post_data([[self.t1.pk]])
        data["m0t0-cubes"] = "999"
        response = self.client.post(self.url, as_multivalue(data, idx, tests))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please correct")
        self.assertFalse(SampleRequest.objects.exists())
        self.link.refresh_from_db()
        self.assertTrue(self.link.is_usable)

    def test_unlisted_test_rejected_when_adding_is_not_allowed(self):
        FormLink.objects.filter(pk=self.link.pk).update(allow_add_forms=False)
        response = self.submit([[self.t2.pk]])
        self.assertContains(response, "not available on this form")
        self.assertFalse(SampleRequest.objects.exists())

    def test_rate_limit(self):
        with self.settings(PUBLIC_FORM_RATE_LIMIT_PER_MINUTE=2):
            from django.core.cache import cache
            cache.clear()
            self.client.get(self.url)
            self.client.get(self.url)
            self.assertEqual(self.client.get(self.url).status_code, 429)

    def test_portal_has_no_staff_urls(self):
        self.assertEqual(self.client.get("/lab/").status_code, 404)
        self.assertEqual(self.client.get("/django-admin/").status_code, 404)


class ReceiveAndListTests(TestCase):
    def setUp(self):
        self.t = factories.test_type(days=3)
        self.party, self.contact = factories.customer()
        self.tech = make_staff(LAB_STAFF, "tech")
        link, _ = services.create_form_link(customer=self.party, contact=self.contact, test_types=[self.t], user=self.tech, send=False)
        version = self.t.latest_version()
        self.request = services.submit(link, [services.MaterialEntry("Cubes", tests=[services.TestEntry(version, {"grade": "M20", "cubes": "3"})])])
        self.sample = self.request.samples.get()
        login_verified(self.client, self.tech)

    def test_receive_sets_due_dates_and_request_status(self):
        self.client.post(reverse("intake:receive", args=[self.sample.pk]), {"condition": "Good", "location": "Tank 1"})
        self.sample.refresh_from_db()
        self.assertIsNotNone(self.sample.received_at)
        job = self.sample.jobs.get()
        self.assertEqual(job.due_date, timezone.localdate() + timedelta(days=3))
        self.request.refresh_from_db()
        self.assertEqual(self.request.status, SampleRequest.Status.RECEIVED)

    def test_lists_details_labels_and_exports(self):
        self.assertContains(self.client.get(reverse("intake:requests")), self.request.request_no)
        self.assertContains(self.client.get(reverse("intake:request_detail", args=[self.request.pk])), self.sample.sample_code)
        labels = self.client.get(reverse("intake:labels", args=[self.request.pk]))
        self.assertContains(labels, "<svg")
        for url in (reverse("intake:requests"), reverse("intake:links")):
            export = self.client.get(url, {"export": "xlsx"})
            self.assertEqual(export["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    def test_accounts_role_cannot_receive(self):
        login_verified(self.client, make_staff(ACCOUNTS, "acc"))
        self.assertEqual(self.client.post(reverse("intake:receive", args=[self.sample.pk])).status_code, 403)
        self.sample.refresh_from_db()
        self.assertIsNone(self.sample.received_at)

    def test_raw_token_never_stored(self):
        party, contact = factories.customer("Other", "9876500002")
        link, raw = services.create_form_link(customer=party, contact=contact, test_types=[self.t], user=self.tech, send=False)
        self.assertEqual(link.token_hash, hash_token(raw))
        self.assertFalse(FormLink.objects.filter(token_hash=raw).exists())
