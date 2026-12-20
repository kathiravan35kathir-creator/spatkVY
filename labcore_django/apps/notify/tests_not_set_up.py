"""Without a real provider nothing is pretended: staff are told the truth, and the start-up key check holds."""
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.accounts.roles import OWNER
from apps.core import factories
from apps.core.startup import check_secrets
from apps.core.testing import login_verified, make_staff
from apps.notify.models import MessageLog
from apps.notify.providers.console import ConsoleWhatsApp
from apps.notify.providers.registry import is_live, not_set_up


@override_settings(NOTIFY_SIMULATE=False, WHATSAPP_PROVIDER="console", SMS_PROVIDER="console", EMAIL_PROVIDER="console")
class NotSetUpTests(TestCase):
    def test_console_reports_not_sent(self):
        result = ConsoleWhatsApp().send_template("9876500001", "x", "en", [])
        self.assertFalse(result.ok)
        self.assertIn("not set up", result.error)
        self.assertFalse(is_live("whatsapp"))
        self.assertEqual(not_set_up(["whatsapp", "email"]), ["WhatsApp", "Email"])

    def test_send_form_link_shows_link_instead_of_claiming_sent(self):
        owner = make_staff(OWNER, "owner")
        login_verified(self.client, owner)
        party, contact = factories.customer()
        party.is_active = True
        party.save()
        t = factories.test_type()
        response = self.client.post(reverse("intake:send"), {"customer": party.pk, "contact_name": contact.name, "mobile": contact.mobile,
                                                                   "test_types": [t.pk], "hours": 72})
        self.assertContains(response, "Send this link yourself")
        self.assertContains(response, "nothing was sent")
        self.assertNotContains(response, "Form link sent to")
        self.assertFalse(MessageLog.objects.filter(status=MessageLog.Status.SENT).exists())


class SecretKeyCheckTests(SimpleTestCase):
    @override_settings(DEBUG=False, SECRET_KEY="unsafe-local-development-key-change-me")
    def test_default_key_refused(self):
        with self.assertRaises(ImproperlyConfigured):
            check_secrets()

    @override_settings(DEBUG=False, SECRET_KEY="x" * 50)
    def test_real_key_accepted(self):
        check_secrets()


class DailyJobsTests(TestCase):
    def _run(self):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command("daily_jobs", stdout=out)
        return out.getvalue()

    @override_settings(AUTO_REMINDERS=False)
    def test_reminders_stay_manual_by_default(self):
        self.assertIn("reminders: manual", self._run())

    @override_settings(AUTO_REMINDERS=True, NOTIFY_SIMULATE=False, WHATSAPP_PROVIDER="console", EMAIL_PROVIDER="console")
    def test_no_reminders_without_messaging_even_when_switched_on(self):
        self.assertIn("reminders: manual", self._run())

    @override_settings(AUTO_REMINDERS=True, NOTIFY_SIMULATE=True)
    def test_reminders_run_when_switched_on_and_ready(self):
        self.assertIn("reminder(s) sent", self._run())
