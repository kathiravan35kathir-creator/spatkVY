"""Daily housekeeping, run by the nightly task (office server) or the SparkVy service (installed copy).

- marks expired form links;
- creates recurring invoices that are due;
- sends payment reminders only when AUTO_REMINDERS=True in .env and WhatsApp or email is set up
  (otherwise reminders stay a button in Tools, so no customer is messaged without the owner deciding).
Safe to run several times a day.
"""
from django.conf import settings
from django.core.management.base import BaseCommand

from apps.intake.tasks import expire_form_links
from apps.notify.providers.registry import is_live
from apps.tools import services


class Command(BaseCommand):
    help = "Expire form links, make due recurring invoices and (if switched on) send payment reminders."

    def handle(self, *args, **options):
        expired = expire_form_links()
        made = services.make_due()
        line = f"{expired} form link(s) expired, {len(made)} recurring invoice(s) made"
        if getattr(settings, "AUTO_REMINDERS", False) and (is_live("whatsapp") or is_live("email")):
            sent, skipped = services.send_reminders()
            line += f", {len(sent)} reminder(s) sent, {len(skipped)} skipped"
        else:
            line += ", reminders: manual (Tools page)"
        self.stdout.write(line + ".")
