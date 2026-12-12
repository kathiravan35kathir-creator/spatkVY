from django.core.management.base import BaseCommand

from apps.tools.services import make_due


class Command(BaseCommand):
    help = "Create the recurring invoices that are due today (safe to run several times a day)."

    def handle(self, *args, **options):
        made = make_due()
        for schedule, doc in made:
            self.stdout.write(f"{schedule.name}: {doc.number or 'draft'} for {doc.party_name}, Rs {doc.total}")
        self.stdout.write(self.style.SUCCESS(f"{len(made)} invoice(s) made."))
