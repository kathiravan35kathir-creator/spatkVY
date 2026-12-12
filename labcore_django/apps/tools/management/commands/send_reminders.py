from django.core.management.base import BaseCommand

from apps.tools.services import send_reminders


class Command(BaseCommand):
    help = "Send payment reminders for overdue invoices (at most one per invoice per week)."

    def handle(self, *args, **options):
        sent, skipped = send_reminders()
        for doc, why in skipped:
            self.stdout.write(f"skipped {doc.number}: {why}")
        self.stdout.write(self.style.SUCCESS(f"{len(sent)} reminder(s) queued, {len(skipped)} skipped."))
