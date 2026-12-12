"""Overdue reminders and recurring invoices. Both are safe to run many times a day: reminders go at most once per
invoice per REMINDER_GAP_DAYS, and a recurring schedule moves its next date forward in the same transaction."""
import calendar
import datetime
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.billing import services as billing
from apps.billing.models import Document
from apps.core import audit
from apps.core.models import AuditLog
from apps.notify.models import MessageLog

from .models import RecurringInvoice

REMINDER_GAP_DAYS = 7
T, S = Document.Type, Document.Status


def add_months(day, months):
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    return datetime.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


# --------------------------------------------------------------------------- recurring invoices

@transaction.atomic
def make_due(today=None, *, user=None):
    """Create the invoices that are due. Returns [(schedule, document)]."""
    today = today or timezone.localdate()
    made = []
    for schedule in RecurringInvoice.objects.select_for_update().filter(is_paused=False, is_deleted=False, next_date__lte=today):
        while schedule.next_date <= today and (schedule.end_date is None or schedule.next_date <= schedule.end_date):
            doc = billing.create_draft(T.INVOICE, schedule.customer, user=user, date=schedule.next_date, lines=billing.lines_of(schedule.source),
                                       bill_discount=schedule.source.bill_discount, price_includes_tax=schedule.source.price_includes_tax,
                                       notes=f"{schedule.name} ({schedule.next_date:%b %Y})")
            if schedule.auto_issue:
                try:
                    doc = billing.issue(doc, user)
                except billing.BillingError:
                    pass  # stays a draft for someone to look at (e.g. period locked)
            made.append((schedule, doc))
            schedule.runs += 1
            schedule.last_document = doc
            schedule.next_date = add_months(schedule.next_date, schedule.every_months)
        if schedule.end_date and schedule.next_date > schedule.end_date:
            schedule.is_paused = True
        schedule.save()
    return made


@transaction.atomic
def schedule_from(doc: Document, *, name, every_months, start, end_date=None, auto_issue=False, user=None) -> RecurringInvoice:
    if doc.doc_type != T.INVOICE or doc.is_draft or doc.status == S.CANCELLED:
        raise ValueError("Use an issued invoice as the pattern.")
    if not 1 <= int(every_months) <= 12:
        raise ValueError("Repeat every 1 to 12 months.")
    if end_date and end_date < start:
        raise ValueError("The end date is before the first date.")
    row = RecurringInvoice.objects.create(customer=doc.customer, source=doc, name=name[:120] or f"Repeat of {doc.number}", every_months=every_months,
                                          next_date=start, end_date=end_date, auto_issue=auto_issue, created_by=user, updated_by=user)
    audit.record(AuditLog.Action.CREATE, row, changes={"from": doc.number, "every_months": every_months, "first": str(start)})
    return row


# --------------------------------------------------------------------------- reminders

def overdue(today=None):
    today = today or timezone.localdate()
    return (Document.objects.filter(doc_type=T.INVOICE, status__in=[S.ISSUED, S.PARTLY_PAID], due_date__lt=today, balance_due__gt=0)
            .select_related("customer").order_by("due_date"))


def last_reminder(doc):
    return MessageLog.objects.filter(template_key="payment_reminder", related_type="billing.document", related_id=str(doc.pk)).order_by("-queued_at").first()


def send_reminders(today=None, *, only=None):
    """Send one reminder per overdue invoice, at most once every REMINDER_GAP_DAYS. Returns (sent, skipped)."""
    from apps.notify import service as notify
    today = today or timezone.localdate()
    cutoff = timezone.now() - datetime.timedelta(days=REMINDER_GAP_DAYS)
    sent, skipped = [], []
    docs = overdue(today)
    if only is not None:
        docs = docs.filter(pk__in=[d.pk for d in only])
    for doc in docs:
        last = last_reminder(doc)
        if last and last.queued_at > cutoff:
            skipped.append((doc, "reminded recently"))
            continue
        mobile = doc.contact_phone or doc.customer.phone_number
        email = doc.contact_email or doc.customer.email
        if not (mobile or email):
            skipped.append((doc, "no phone or email"))
            continue
        link = doc.payment_links.filter(status="created").first() if hasattr(doc, "payment_links") else None
        context = {"name": doc.contact_name or doc.party_name, "number": doc.number, "amount": f"{doc.balance_due:.2f}",
                   "due_date": doc.due_date.strftime("%d/%m/%Y"), "days": (today - doc.due_date).days, "url": link.url if link else ""}
        with transaction.atomic():
            logs = notify.send("payment_reminder", mobile=mobile, email=email, context=context, customer=doc.customer, related=doc)
        (sent if logs else skipped).append((doc, "sent" if logs else "no channel"))
    return sent, skipped
