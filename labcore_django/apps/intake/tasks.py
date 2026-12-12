from celery import shared_task
from django.utils import timezone

from .models import FormLink


@shared_task
def expire_form_links():
    """Hourly: mark links past their expiry so lists and reports show the right status."""
    return FormLink.objects.filter(status__in=[FormLink.Status.SENT, FormLink.Status.OPENED], expires_at__lte=timezone.now()).update(status=FormLink.Status.EXPIRED)
