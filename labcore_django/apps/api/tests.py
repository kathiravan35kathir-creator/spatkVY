"""Desktop API: sign-in (password + authenticator + rotating refresh), permissions per role, lab flow end to end."""
from django.test import TestCase
from django.urls import reverse
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework.test import APIClient

from apps.accounts.roles import ACCOUNTS, LAB_STAFF, OWNER
from apps.core import factories
from apps.core.models import AuditLog
from apps.core.testing import make_staff
from apps.lab.models import TestJob

from .auth import issue_tokens

PASSWORD = "Str0ng-pass-word!"


def totp_code(device):
    return f"{TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift).token():06d}"


def bearer(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer " + issue_tokens(user, otp=True)["access"])
    return client


class AuthFlowTests(TestCase):
    def setUp(self):
        self.user = make_staff(OWNER, "owner")
        self.device = TOTPDevice.objects.create(user=self.user, name="phone", confirmed=True)
        self.client = APIClient()
        from django.core.cache import cache
        cache.clear()  # throttle counters live in the cache

    def login(self, password=PASSWORD):
        return self.client.post(reverse("api:login"), {"username": "owner", "password": password}, format="json")

    def test_password_then_code_then_tokens(self):
        first = self.login()
        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.data["otp_required"])
        self.assertNotIn("access", first.data)
        tokens = self.client.post(reverse("api:otp"), {"challenge": first.data["challenge"], "code": totp_code(self.device)}, format="json")
        self.assertEqual(tokens.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + tokens.data["access"])
        me = self.client.get(reverse("api:me"))
        self.assertEqual((me.data["username"], me.data["role"]), ("owner", OWNER))
        self.assertIn("view", me.data["modules"]["sales"])
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.LOGIN_OK, changes__via="desktop").exists())

    def test_wrong_password_and_wrong_code(self):
        bad = self.login("nope")
        self.assertEqual(bad.status_code, 401)
        self.assertEqual(bad["Content-Type"], "application/problem+json")
        first = self.login()
        wrong = self.client.post(reverse("api:otp"), {"challenge": first.data["challenge"], "code": "000000"}, format="json")
        self.assertEqual(wrong.status_code, 401)
        forged = self.client.post(reverse("api:otp"), {"challenge": first.data["challenge"] + "x", "code": totp_code(self.device)}, format="json")
        self.assertEqual(forged.status_code, 401)

    def test_no_authenticator_means_set_it_up_on_web_first(self):
        self.device.delete()
        self.assertEqual(self.login().status_code, 403)

    def test_token_without_second_factor_is_refused(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer " + issue_tokens(self.user, otp=False)["access"])
        self.assertEqual(client.get(reverse("api:me")).status_code, 401)

    def test_refresh_rotates_and_old_refresh_dies(self):
        tokens = issue_tokens(self.user, otp=True)
        new = self.client.post(reverse("api:refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(new.status_code, 200)
        self.assertNotEqual(new.data["refresh"], tokens["refresh"])
        reused = self.client.post(reverse("api:refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(reused.status_code, 401)
        self.client.post(reverse("api:logout"), {"refresh": new.data["refresh"]}, format="json")
        self.assertEqual(self.client.post(reverse("api:refresh"), {"refresh": new.data["refresh"]}, format="json").status_code, 401)

    def test_disabled_user_loses_access(self):
        client = bearer(self.user)
        self.user.is_active = False
        self.user.save()
        self.assertEqual(client.get(reverse("api:me")).status_code, 401)

    def test_anonymous_and_garbage_tokens(self):
        self.assertEqual(APIClient().get(reverse("api:me")).status_code, 401)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer not.a.token")
        self.assertEqual(client.get(reverse("api:samples")).status_code, 401)

    def test_login_is_rate_limited(self):
        from unittest import mock
        from django.core.cache import cache
        from rest_framework.throttling import ScopedRateThrottle
        cache.clear()
        self.addCleanup(cache.clear)
        mock.patch.object(ScopedRateThrottle, "THROTTLE_RATES", {"user": "1000/min", "auth": "3/min"}).start()
        self.addCleanup(mock.patch.stopall)
        codes = [self.login("x").status_code for _ in range(4)]
        self.assertEqual(codes[-1], 429)


class LabFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_staff(OWNER, "owner")
        cls.acc = make_staff(ACCOUNTS, "acc")
        cls.tech = make_staff(LAB_STAFF, "tech")
        cls.t = factories.test_type()
        cls.party, cls.contact = factories.customer()

    def register(self, client, **extra):
        body = {"customer": str(self.party.pk), "contact": str(self.contact.pk), "customer_reference": "PO-7",
                "materials": [{"material": "ZnO powder", "tests": [{"test_type": str(self.t.pk), "values": {"grade": "M20", "cubes": "3"}}]}], **extra}
        return client.post(reverse("api:register"), body, format="json")

    def test_counter_registration_scan_receive_test_and_report(self):
        tech = bearer(self.tech)
        created = self.register(tech, receive_now=True)
        self.assertEqual(created.status_code, 201, created.data)
        sample = created.data["samples"][0]
        self.assertIsNotNone(sample["received_at"])
        self.assertTrue(sample["qr_payload"].endswith(f"/lab/s/{sample['sample_code']}/"))
        job_id = sample["jobs"][0]["id"]
        self.assertIsNotNone(sample["jobs"][0]["due_date"])

        scan = tech.get(reverse("api:by_code", args=[sample["sample_code"].lower()]))
        self.assertEqual((scan.data["kind"], scan.data["id"]), ("sample", sample["id"]))
        scan_job = tech.get(reverse("api:by_code", args=[sample["jobs"][0]["job_code"]]))
        self.assertEqual(scan_job.data["kind"], "test")

        job = tech.get(reverse("api:test", args=[job_id])).data
        self.assertEqual([a["status"] for a in job["next_actions"]], ["in_testing", "on_hold", "rejected"])
        started = tech.post(reverse("api:test_status", args=[job_id]), {"status": "in_testing"}, format="json")
        self.assertEqual(started.data["status"], "in_testing")
        self.assertEqual(started.data["status_label"], "In Progress")
        missing = tech.post(reverse("api:test_status", args=[job_id]), {"status": "completed"}, format="json")
        self.assertEqual(missing.status_code, 400)
        self.assertIn("strength", missing.data["detail"].lower())
        bad = tech.put(reverse("api:test_results", args=[job_id]), {"values": {"strength": "abc"}}, format="json")
        self.assertEqual(bad.status_code, 400)
        saved = tech.put(reverse("api:test_results", args=[job_id]), {"values": {"strength": "31.5"}, "lab_notes": "ok"}, format="json")
        self.assertEqual(saved.data["result_data"]["strength"], "31.5")
        done = tech.post(reverse("api:test_status", args=[job_id]), {"status": "completed"}, format="json")
        self.assertEqual(done.data["status"], "completed")
        report = tech.post(reverse("api:test_status", args=[job_id]), {"status": "report_uploaded", "report": factories.pdf()}, format="multipart")
        self.assertEqual(report.data["status_label"], "Report Ready")
        link = tech.get(reverse("api:file_link", args=[report.data["report_file_id"]]))
        self.assertIn("/files/signed/", link.data["url"])
        self.assertEqual([h["new_status"] for h in report.data["history"]], ["pending", "in_testing", "completed", "report_uploaded"])

    def test_hold_and_reject_need_a_reason(self):
        tech = bearer(self.tech)
        job_id = self.register(tech, receive_now=True).data["samples"][0]["jobs"][0]["id"]
        no_reason = tech.post(reverse("api:test_status", args=[job_id]), {"status": "on_hold"}, format="json")
        self.assertEqual(no_reason.status_code, 400)
        held = tech.post(reverse("api:test_status", args=[job_id]), {"status": "on_hold", "note": "Waiting for more sample"}, format="json")
        self.assertEqual(held.data["status"], "on_hold")
        self.assertEqual({a["status"] for a in held.data["next_actions"]}, {"pending", "in_testing", "rejected"})
        rejected = tech.post(reverse("api:test_status", args=[job_id]), {"status": "rejected", "note": "Sample degraded"}, format="json")
        self.assertEqual(rejected.data["status"], "rejected")
        self.assertEqual(rejected.data["next_actions"], [])
        self.assertEqual(rejected.data["history"][-1]["note"], "Sample degraded")
        from apps.billing.services import billable_jobs
        from apps.intake.models import SampleRequest
        self.assertFalse(billable_jobs(SampleRequest.objects.get()).exists())

    def test_assign_priority_and_lost_update_guard(self):
        owner = bearer(self.owner)
        job = self.register(owner).data["samples"][0]["jobs"][0]
        detail = owner.get(reverse("api:test", args=[job["id"]])).data
        ok = owner.post(reverse("api:test_assign", args=[job["id"]]), {"assigned_to": self.tech.pk, "priority": "urgent"}, format="json",
                        HTTP_IF_MATCH=detail["version"])
        self.assertEqual((ok.data["assigned_to"], ok.data["priority"]), ("tech", "urgent"))
        stale = owner.post(reverse("api:test_assign", args=[job["id"]]), {"assigned_to": None}, format="json", HTTP_IF_MATCH=detail["version"])
        self.assertEqual(stale.status_code, 409)
        mine = bearer(self.tech).get(reverse("api:tests"), {"mine": "1"})
        self.assertEqual(mine.data["count"], 1)
        dash = owner.get(reverse("api:lab_dashboard")).data
        self.assertEqual(dash["workload"][0]["username"], "tech")

    def test_registration_validates_test_values(self):
        body = {"customer": str(self.party.pk), "contact": str(self.contact.pk),
                "materials": [{"material": "x", "tests": [{"test_type": str(self.t.pk), "values": {"grade": "", "cubes": "abc"}}]}]}
        response = bearer(self.tech).post(reverse("api:register"), body, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("materials[0].tests[0]", response.data["errors"])
        self.assertFalse(TestJob.objects.exists())

    def test_contact_must_belong_to_customer(self):
        other, other_contact = factories.customer("Other", "9876500999")
        response = self.register(bearer(self.tech), contact=str(other_contact.pk))
        self.assertEqual(response.status_code, 404)

    def test_form_link_create(self):
        response = bearer(self.acc).post(reverse("api:form_links"), {"customer": str(self.party.pk), "contact": str(self.contact.pk),
                                                                      "test_types": [str(self.t.pk)], "send": False}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertIn("/f/", response.data["url"])


class ClientApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_staff(OWNER, "owner")
        cls.tech = make_staff(LAB_STAFF, "tech")

    def test_create_update_with_version_and_search(self):
        api = bearer(self.owner)
        created = api.post(reverse("api:clients"), {"party_name": "Anna University", "phone_number": "9876543210",
                                                    "customer_category": "academy", "state_code": "33"}, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        pk = created.data["id"]
        self.assertTrue(created.data["party_code"].startswith("CUS-"))
        contact = api.post(reverse("api:client_contacts", args=[pk]), {"name": "Dr Priya", "mobile": "9876500123"}, format="json")
        self.assertEqual(contact.status_code, 201)
        detail = api.get(reverse("api:client", args=[pk])).data
        patched = api.patch(reverse("api:client", args=[pk]), {"credit_days": 30}, format="json", HTTP_IF_MATCH=detail["version"])
        self.assertEqual(patched.data["credit_days"], 30)
        stale = api.patch(reverse("api:client", args=[pk]), {"credit_days": 45}, format="json", HTTP_IF_MATCH=detail["version"])
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(api.get(reverse("api:clients"), {"q": "priya"}).data["count"], 1)
        bad = api.post(reverse("api:clients"), {"party_name": "X", "phone_number": "9876543211", "gst_registered": True}, format="json")
        self.assertEqual(bad.status_code, 400)

    def test_sync_returns_changed_masters(self):
        factories.test_type()
        factories.customer("Synced Co", "9876500555")
        data = bearer(self.tech).get(reverse("api:sync")).data
        self.assertEqual([c["party_name"] for c in data["clients"]], ["Synced Co"])
        self.assertEqual(len(data["test_types"]), 1)
        self.assertEqual(data["contacts"][0]["customer"], data["clients"][0]["id"])
        later = bearer(self.tech).get(reverse("api:sync"), {"since": data["server_time"]}).data
        self.assertEqual(later["clients"], [])


class ApiPermissionMatrixTests(TestCase):
    """Role x endpoint. Lab Staff never reaches money; Accounts never edits results."""

    @classmethod
    def setUpTestData(cls):
        cls.users = {r: make_staff(r, r.lower().replace(" ", "")) for r in (OWNER, ACCOUNTS, LAB_STAFF)}
        cls.t = factories.test_type()
        cls.party, cls.contact = factories.customer()

    def test_matrix(self):
        ALLOW, DENY = True, False
        job_id = None
        tech = bearer(self.users[LAB_STAFF])
        reg = tech.post(reverse("api:register"), {"customer": str(self.party.pk), "contact": str(self.contact.pk), "receive_now": True,
                                                  "materials": [{"material": "x", "tests": [{"test_type": str(self.t.pk), "values": {"grade": "M20", "cubes": "1"}}]}]},
                        format="json")
        job_id = reg.data["samples"][0]["jobs"][0]["id"]
        rows = [
            ("get", reverse("api:me"), None, ALLOW, ALLOW, ALLOW),
            ("get", reverse("api:clients"), None, ALLOW, ALLOW, ALLOW),
            ("post", reverse("api:clients"), {"party_name": "Q", "phone_number": "9876500777"}, ALLOW, ALLOW, DENY),
            ("get", reverse("api:client_ledger", args=[self.party.pk]), None, ALLOW, ALLOW, DENY),
            ("get", reverse("api:test_types"), None, ALLOW, ALLOW, ALLOW),
            ("get", reverse("api:samples"), None, ALLOW, ALLOW, ALLOW),
            ("get", reverse("api:tests"), None, ALLOW, ALLOW, ALLOW),
            ("put", reverse("api:test_results", args=[job_id]), {"values": {}}, ALLOW, DENY, ALLOW),
            ("post", reverse("api:test_assign", args=[job_id]), {"assigned_to": None}, ALLOW, DENY, ALLOW),
            ("get", reverse("api:lab_dashboard"), None, ALLOW, ALLOW, ALLOW),
        ]
        for method, url, body, *expected in rows:
            for role, allowed in zip((OWNER, ACCOUNTS, LAB_STAFF), expected):
                with self.subTest(url=url, method=method, role=role):
                    response = getattr(bearer(self.users[role]), method)(url, body, format="json")
                    self.assertEqual(response.status_code != 403, allowed, (response.status_code, getattr(response, "data", None)))

    def test_accounts_cannot_change_test_status(self):
        tech = bearer(self.users[LAB_STAFF])
        reg = tech.post(reverse("api:register"), {"customer": str(self.party.pk), "contact": str(self.contact.pk), "receive_now": True,
                                                  "materials": [{"material": "x", "tests": [{"test_type": str(self.t.pk), "values": {"grade": "M20", "cubes": "1"}}]}]},
                        format="json")
        job_id = reg.data["samples"][0]["jobs"][0]["id"]
        response = bearer(self.users[ACCOUNTS]).post(reverse("api:test_status", args=[job_id]), {"status": "in_testing"}, format="json")
        self.assertEqual(response.status_code, 403)


class SchemaTests(TestCase):
    def test_openapi_schema_builds_for_signed_in_staff(self):
        from apps.core.testing import login_verified
        login_verified(self.client, make_staff(OWNER, "owner"))
        response = self.client.get(reverse("api:schema"), HTTP_ACCEPT="application/vnd.oai.openapi+json")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"/api/v1/tests/{id}/status/", response.content)

    def test_schema_needs_web_login(self):
        self.assertEqual(self.client.get(reverse("api:schema")).status_code, 302)
