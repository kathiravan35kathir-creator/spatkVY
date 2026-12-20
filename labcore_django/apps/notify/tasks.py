import logging

from celery import shared_task
from django.utils import timezone

from . import templates
from .models import MessageLog
from .providers import registry
from .providers.base import EmailMessageData

logger = logging.getLogger("svy.notify")
MAX_ATTEMPTS = 3


def _attachments(log):
    """The stored PDF a message refers to (only ever one of this customer's own files)."""
    file_id = (log.context or {}).get("attachment_id")
    if not file_id:
        return []
    from apps.files.models import StoredFile
    from apps.files.services import storage
    stored = StoredFile.objects.filter(pk=file_id, customer=log.customer).first()
    if stored is None:
        return []
    with storage().open(stored.storage_key, "rb") as handle:
        return [(stored.original_name, handle.read(), stored.content_type or "application/pdf")]


@shared_task(bind=True, max_retries=MAX_ATTEMPTS - 1, default_retry_delay=60)
def deliver(self, log_id: str):
    log = MessageLog.objects.filter(pk=log_id).first()
    if log is None or log.status not in (MessageLog.Status.QUEUED, MessageLog.Status.FAILED):
        return
    rendered = templates.render(log.template_key, log.context)
    if log.channel == MessageLog.Channel.WHATSAPP:
        provider = registry.whatsapp()
        from django.conf import settings
        result = provider.send_template(log.to_address, rendered["whatsapp_name"], settings.WA_TEMPLATE_LANGUAGE, rendered["whatsapp_params"])
    elif log.channel == MessageLog.Channel.SMS:
        provider = registry.sms()
        result = provider.send(log.to_address, rendered["sms_template_id"], rendered["sms_text"], log.context)
    else:
        provider = registry.email()
        result = provider.send(EmailMessageData(log.to_address, rendered["email_subject"], rendered["email_html"], rendered["email_text"],
                                                attachments=_attachments(log)))
    log.provider = provider.name
    log.attempts += 1
    if result.ok:
        log.status, log.sent_at, log.provider_message_id, log.error = MessageLog.Status.SENT, timezone.now(), result.provider_message_id, ""
        log.save()
        return
    log.status, log.error = MessageLog.Status.FAILED, result.error
    log.save()
    if result.retryable and log.attempts < MAX_ATTEMPTS:
        log.status = MessageLog.Status.QUEUED
        log.save(update_fields=["status"])
        raise self.retry()
    if log.channel == MessageLog.Channel.WHATSAPP:
        _fallback_to_sms(log)


def _fallback_to_sms(log: MessageLog):
    if log.fallbacks.exists():
        return
    sms = MessageLog.objects.create(customer=log.customer, channel=MessageLog.Channel.SMS, template_key=log.template_key,
                                    to_address=log.to_address, context=log.context, related_type=log.related_type,
                                    related_id=log.related_id, fallback_of=log)
    logger.warning("WhatsApp failed for %s, falling back to SMS", log.pk)
    deliver.delay(str(sms.pk))
