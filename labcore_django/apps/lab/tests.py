from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import ACCOUNTS, LAB_STAFF, OWNER
from apps.core import factories
from apps.core.models import AuditLog
from apps.core.testing import login_verified, make_staff
from apps.intake import services as intake
from apps.notify.models import MessageLog

from . import queries, services
from .models import TestJob, TestJobStatusLog

S = TestJob.Status


def make_job(user, received=True, party=None):
    t = factories.test_type()
    party, contact = party or factories.customer()
    link, _ = intake.create_form_link(customer=party, contact=contact, test_types=[t], user=user, send=False)
    req = intake.submit(link, [intake.MaterialEntry("Cubes", tests=[intake.TestEntry(t.latest_version(), {"grade": "M20", "cubes": "3"})])])
    sample = req.samples.get()
    if received:
        intake.receive_sample(sample, user)
    return sample.jobs.get()


class StatusFlowTests(TestCase):
    def setUp(self):
        self.tech = make_staff(LAB_STAFF, "tech")
        self.job = make_job(self.tech)

    def test_full_flow_is_logged_and_notifies_customer(self):
        services.change_status(self.job, S.IN_TESTING, self.tech)
        services.save_results(self.job, self.tech, {"strength": "31.5"}, {})
        services.change_status(self.job, S.COMPLETED, self.tech)
        with self.captureOnCommitCallbacks(execute=True):
            services.change_status(self.job, S.REPORT_UPLOADED, self.tech, report_upload=factories.pdf())
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, S.REPORT_UPLOADED)
        self.assertIsNotNone(self.job.report_file)
        steps = list(self.job.status_logs.values_list("old_status", "new_status", "changed_by__username"))
        self.assertEqual(steps, [("", "pending", None), ("pending", "in_testing", "tech"), ("in_testing", "completed", "tech"), ("completed", "report_uploaded", "tech")])
        self.assertEqual(AuditLog.objects.filter(action=AuditLog.Action.STATUS, object_id=str(self.job.pk)).count(), 3)
        self.assertEqual(set(MessageLog.objects.filter(template_key="report_ready").values_list("channel", flat=True)), {"whatsapp", "email"})

    def test_cannot_skip_steps_or_start_unreceived(self):
        with self.assertRaises(ValidationError):
            services.change_status(self.job, S.COMPLETED, self.tech)
        unreceived = make_job(self.tech, received=False, party=factories.customer("B", "9876500003"))
        with self.assertRaises(ValidationError):
            services.change_status(unreceived, S.IN_TESTING, self.tech)

    def test_required_results_before_complete_and_pdf_only_report(self):
        services.change_status(self.job, S.IN_TESTING, self.tech)
        with self.assertRaises(ValidationError):
            services.change_status(self.job, S.COMPLETED, self.tech)
        services.save_results(self.job, self.tech, {"strength": "30"}, {})
        services.change_status(self.job, S.COMPLETED, self.tech)
        from django.core.files.uploadedfile import SimpleUploadedFile
        with self.assertRaises(ValidationError):
            services.change_status(self.job, S.REPORT_UPLOADED, self.tech, report_upload=SimpleUploadedFile("r.png", factories.PNG_BYTES))

    def test_retest_needs_note_and_cancel_is_owner_only(self):
        services.change_status(self.job, S.IN_TESTING, self.tech)
        services.save_results(self.job, self.tech, {"strength": "30"}, {})
        services.change_status(self.job, S.COMPLETED, self.tech)
        with self.assertRaises(ValidationError):
            services.change_status(self.job, S.IN_TESTING, self.tech)
        services.change_status(self.job, S.IN_TESTING, self.tech, note="Cube cracked during capping")
        with self.assertRaises(PermissionDenied):
            services.change_status(self.job, S.CANCELLED, self.tech, note="x")
        services.change_status(self.job, S.CANCELLED, make_staff(OWNER, "boss"), note="Customer withdrew")

    def test_status_log_is_append_only(self):
        log = TestJobStatusLog.objects.filter(job=self.job).first()
        with self.assertRaises(RuntimeError):
            log.save()
        with self.assertRaises(RuntimeError):
            log.delete()

    def test_overdue(self):
        TestJob.objects.filter(pk=self.job.pk).update(due_date=timezone.localdate() - timedelta(days=1))
        self.job.refresh_from_db()
        self.assertTrue(self.job.is_overdue)
        self.assertEqual(queries.dashboard_counts()["overdue"], 1)
        TestJob.objects.filter(pk=self.job.pk).update(status=S.REPORT_UPLOADED)
        self.assertEqual(queries.dashboard_counts()["overdue"], 0)


class LabViewTests(TestCase):
    def setUp(self):
        self.tech = make_staff(LAB_STAFF, "tech")
        self.job = make_job(self.tech)
        login_verified(self.client, self.tech)

    def test_scan_search_redirects_to_sample(self):
        response = self.client.get(reverse("lab:panel"), {"q": self.job.sample.sample_code.lower()})
        self.assertRedirects(response, reverse("lab:sample", args=[self.job.sample.sample_code]), fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse("search"), {"q": self.job.job_code}), reverse("lab:job", args=[self.job.pk]), fetch_redirect_response=False)

    def test_job_screen_flow(self):
        url = reverse("lab:job", args=[self.job.pk])
        self.assertContains(self.client.get(url), "Start test")
        self.client.post(reverse("lab:job_status", args=[self.job.pk]), {"new_status": "in_testing"})
        self.assertContains(self.client.get(url), "Save results")
        self.client.post(reverse("lab:job_results", args=[self.job.pk]), {"r-strength": "28.4", "lab_notes": "ok"})
        self.client.post(reverse("lab:job_status", args=[self.job.pk]), {"new_status": "completed"})
        self.client.post(reverse("lab:job_status", args=[self.job.pk]), {"new_status": "report_uploaded", "report": factories.pdf()})
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, S.REPORT_UPLOADED)
        self.assertEqual(self.job.result_data["strength"], "28.4")

    def test_board_filters_and_export(self):
        board = self.client.get(reverse("lab:board"), {"status": "pending"})
        self.assertContains(board, self.job.job_code)
        self.assertNotContains(self.client.get(reverse("lab:board"), {"status": "completed"}), self.job.job_code)
        self.assertContains(self.client.get(reverse("lab:board"), {"view": "kanban"}), "kanban")
        self.assertEqual(self.client.get(reverse("lab:board"), {"export": "xlsx"}).status_code, 200)

    def test_accounts_can_view_but_not_change_status(self):
        login_verified(self.client, make_staff(ACCOUNTS, "acc"))
        self.assertEqual(self.client.get(reverse("lab:job", args=[self.job.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse("lab:job_status", args=[self.job.pk]), {"new_status": "in_testing"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("lab:job_results", args=[self.job.pk]), {"r-strength": "1"}).status_code, 403)


class LivePipelineTests(TestCase):
    """The dashboard's live test pipeline puts each test in the right stage and its counts match the summary cards."""

    def test_stages_and_counts(self):
        user = make_staff(OWNER, "owner")
        waiting = make_job(user, received=False)
        received = make_job(user)
        testing = make_job(user); services.change_status(testing, S.IN_TESTING, user)
        stages = {s["key"]: s for s in queries.live_pipeline(queries.dashboard_counts())}
        self.assertEqual([j.pk for j in stages["awaiting"]["jobs"]], [waiting.pk])
        self.assertEqual([j.pk for j in stages["received"]["jobs"]], [received.pk])
        self.assertEqual([j.pk for j in stages["testing"]["jobs"]], [testing.pk])
        self.assertEqual({k: s["count"] for k, s in stages.items()}, {"awaiting": 1, "received": 1, "testing": 1, "report_due": 0, "ready": 0})
        login_verified(self.client, user)
        response = self.client.get(reverse("core:dashboard_live"))
        self.assertContains(response, "Live test pipeline")
        self.assertContains(response, f'data-job="{testing.pk}"')
