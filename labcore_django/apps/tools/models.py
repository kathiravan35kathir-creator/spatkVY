"""Recurring invoices (PLAN.md §13.8). Staff-only schedule rows; every invoice they make is an ordinary
billing Document made through billing.services."""
from django.db import models

from apps.core.models import BusinessModel


class RecurringInvoice(BusinessModel):
    customer = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    source = models.ForeignKey("billing.Document", on_delete=models.PROTECT, related_name="+",
                               help_text="Each new invoice copies this invoice's lines and prices")
    name = models.CharField(max_length=120, help_text="e.g. Monthly AMC – water testing")
    every_months = models.PositiveSmallIntegerField(default=1)
    next_date = models.DateField(db_index=True)
    end_date = models.DateField(null=True, blank=True)
    auto_issue = models.BooleanField("Issue automatically", default=False,
                                     help_text="Off: a draft is made for you to check and issue. On: it is issued straight away.")
    is_paused = models.BooleanField(default=False)
    runs = models.PositiveIntegerField(default=0)
    last_document = models.ForeignKey("billing.Document", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["next_date", "name"]
        permissions = [("run_automation", "Can run reminders and recurring invoices now")]

    def __str__(self):
        return self.name
