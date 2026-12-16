"""Reception's sample entry (the digital inward ledger) and the tester portal it feeds."""
from django.test import TestCase
from django.urls import reverse

from apps.accounts.roles import LAB_STAFF, OWNER, RECEPTION
from apps.core import factories
from apps.core.models import AuditLog
from apps.core.testing import login_verified, make_staff
from apps.lab import services as lab
from apps.lab.models import TestJob
from apps.parties.models import Party

from .models import SampleRequest

S = TestJob.Status


def entry_post(test_type, **extra):
    """One parcel with two samples: the first with one test (details left blank), the second with two."""
    data = {
        "customer_name": "Walk-in Labs", "contact_name": "Ravi", "mobile": "9876543210", "reference": "DTDC 123",
        "condition": "Sealed", "location": "Shelf A2",
        "material_index": ["0", "1"],
        "m0-material": "ZnO powder", "m0-quantity": "50 mg", "m0-test_index": ["0"], "m0t0-test_type": str(test_type.pk),
        "m1-material": "Film B", "m1-test_index": ["0", "1"],
        "m1t0-test_type": str(test_type.pk), "m1t1-test_type": str(test_type.pk), "m1t1-grade": "M25", "m1t1-cubes": "3",
    }
    data.update(extra)
    return data


class InwardEntryTests(TestCase):
    def setUp(self):
        self.t = factories.test_type()
        self.desk = make_staff(RECEPTION, "desk")
        login_verified(self.client, self.desk)

    def test_entry_creates_received_samples_and_tests(self):
        response = self.client.post(reverse("intake:inward_new"), entry_post(self.t))
        req = SampleRequest.objects.get()
        self.assertRedirects(response, reverse("intake:inward_slip", args=[req.pk]))
        self.assertIsNone(req.form_link)
        self.assertEqual((req.customer_name, req.contact_name, req.customer_reference), ("Walk-in Labs", "Ravi", "DTDC 123"))
        self.assertTrue(Party.objects.filter(party_name="Walk-in Labs").exists())
        samples = list(req.samples.order_by("sample_code"))
        self.assertEqual([s.material for s in samples], ["ZnO powder", "Film B"])
        for s in samples:  # received at once, so testers see them straight away
            self.assertEqual((s.received_by, s.storage_location, s.condition_on_receipt), (self.desk, "Shelf A2", "Sealed"))
            self.assertEqual(s.customer_id, req.customer_id)
        jobs = TestJob.objects.filter(sample__request=req).order_by("job_code")
        self.assertEqual(jobs.count(), 3)
        self.assertTrue(all(j.due_date for j in jobs))
        self.assertIn(jobs[0].intake_data.get("grade"), ("", None))  # optional at reception
        self.assertEqual(jobs[2].intake_data["grade"], "M25")
        self.assertIn("Entered at reception", jobs[0].status_logs.get().note)
        self.assertEqual(req.status, SampleRequest.Status.RECEIVED)
        self.assertTrue(AuditLog.objects.filter(object_id=str(req.pk)).exists())

    def test_existing_customer_without_mobile_uses_their_contact(self):
        party, contact = factories.customer()
        data = entry_post(self.t, customer=str(party.pk), customer_name="", contact_name="", mobile="")
        self.client.post(reverse("intake:inward_new"), data)
        req = SampleRequest.objects.get()
        self.assertEqual((req.customer_id, req.mobile), (party.pk, contact.mobile))

    def test_sample_without_test_is_refused(self):
        data = entry_post(self.t)
        data["m1-test_index"] = []
        response = self.client.post(reverse("intake:inward_new"), data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Add at least one analysis")
        self.assertFalse(SampleRequest.objects.exists())

    def test_new_customer_needs_mobile(self):
        response = self.client.post(reverse("intake:inward_new"), entry_post(self.t, mobile=""))
        self.assertContains(response, "Enter a mobile number for the new customer")
        self.assertFalse(SampleRequest.objects.exists())

    def test_register_lists_entries_and_exports(self):
        self.client.post(reverse("intake:inward_new"), entry_post(self.t))
        page = self.client.get(reverse("intake:inward_register"))
        self.assertContains(page, "ZnO powder")
        self.assertContains(page, "Walk-in Labs")
        export = self.client.get(reverse("intake:inward_register"), {"export": "xlsx"})
        self.assertEqual(export.status_code, 200)

    def test_reception_lands_on_entry_and_sees_no_billing_or_lab(self):
        self.assertRedirects(self.client.get(reverse("core:dashboard")), reverse("intake:inward_new"))
        menu = self.client.get(reverse("intake:inward_new")).content.decode()
        self.assertNotIn(reverse("billing:dashboard"), menu)
        self.assertNotIn(reverse("lab:board"), menu)
        self.client.post(reverse("intake:inward_new"), entry_post(self.t))
        job = TestJob.objects.first()
        self.assertEqual(self.client.get(reverse("lab:job", args=[job.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("lab:job_take", args=[job.pk])).status_code, 403)


class TesterPortalTests(TestCase):
    def setUp(self):
        self.t = factories.test_type()
        self.desk = make_staff(RECEPTION, "desk")
        self.owner = make_staff(OWNER, "owner")
        self.anu = make_staff(LAB_STAFF, "anu")
        self.bala = make_staff(LAB_STAFF, "bala")
        login_verified(self.client, self.desk)
        self.client.post(reverse("intake:inward_new"), entry_post(self.t))
        self.jobs = list(TestJob.objects.order_by("job_code"))

    def test_take_and_first_one_wins(self):
        lab.take_job(self.jobs[0], self.anu)
        with self.assertRaisesMessage(Exception, "already taken by anu"):
            lab.take_job(self.jobs[0], self.bala)
        login_verified(self.client, self.bala)
        response = self.client.post(reverse("lab:job_take", args=[self.jobs[0].pk]), follow=True)
        self.assertContains(response, "already taken by anu")
        self.jobs[0].refresh_from_db()
        self.assertEqual(self.jobs[0].assigned_to, self.anu)

    def test_my_work_groups_by_sample_with_counts(self):
        film_jobs = [j for j in self.jobs if j.sample.material == "Film B"]
        lab.take_job(film_jobs[0], self.anu)
        lab.change_status(film_jobs[0], S.IN_TESTING, self.anu)
        lab.take_job(film_jobs[1], self.bala)
        login_verified(self.client, self.anu)
        self.assertRedirects(self.client.get(reverse("core:dashboard")), reverse("lab:my_work"))
        page = self.client.get(reverse("lab:my_work"))
        groups = page.context["work"]["groups"]
        self.assertEqual([g["sample"].material for g in groups], ["Film B"])
        self.assertEqual(groups[0]["counts"], {"todo": 1, "ongoing": 1, "done": 0})
        self.assertContains(page, "Walk-in Labs")
        self.assertEqual(page.context["work"]["totals"]["ongoing"], 1)
        self.assertEqual(page.context["queue"]["count"], 1)  # the ZnO test nobody has taken
        self.assertEqual(self.client.get(reverse("lab:my_work_live")).status_code, 200)

    def test_owner_assigns_and_only_to_testers(self):
        login_verified(self.client, self.owner)
        self.client.post(reverse("lab:job_assign", args=[self.jobs[0].pk]), {"assigned_to": self.bala.pk})
        self.jobs[0].refresh_from_db()
        self.assertEqual(self.jobs[0].assigned_to, self.bala)
        response = self.client.post(reverse("lab:job_assign", args=[self.jobs[0].pk]), {"assigned_to": self.desk.pk}, follow=True)
        self.assertContains(response, "Choose someone who can run tests")
        self.jobs[0].refresh_from_db()
        self.assertEqual(self.jobs[0].assigned_to, self.bala)
        login_verified(self.client, self.anu)  # testers cannot reassign
        self.assertEqual(self.client.post(reverse("lab:job_assign", args=[self.jobs[0].pk]), {"assigned_to": self.anu.pk}).status_code, 403)

    def test_tester_fills_details_reception_left_blank(self):
        job = self.jobs[0]
        login_verified(self.client, self.anu)
        self.assertContains(self.client.get(reverse("lab:job", args=[job.pk])), "Save details")
        self.client.post(reverse("lab:job_intake", args=[job.pk]), {"d-grade": "M20", "d-cubes": "6"})
        job.refresh_from_db()
        self.assertEqual((job.intake_data["grade"], job.intake_data["cubes"]), ("M20", "6"))

    def test_owner_dashboard_shows_inward_and_team(self):
        lab.take_job(self.jobs[0], self.anu)
        login_verified(self.client, self.owner)
        page = self.client.get(reverse("core:dashboard"))
        self.assertEqual(page.context["inward"]["samples"], 2)
        self.assertEqual(page.context["inward"]["tests"], 3)
        rows = {r["name"]: r for r in page.context["team"]["rows"]}
        self.assertEqual(rows["anu"]["todo"], 1)
        self.assertEqual(page.context["team"]["unassigned"], 2)
        self.assertContains(page, "Team workload")
        self.assertContains(page, "Today's inward")
