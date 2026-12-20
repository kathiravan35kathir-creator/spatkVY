"""Fallback provider used when WhatsApp / SMS / email is not set up.

With NOTIFY_SIMULATE on (development and tests) it pretends to send: it logs the message and keeps the
last few in OUTBOX. Everywhere else it reports "not sent", so staff are never told a message went out
when nothing left the PC.
"""
import logging
import uuid
from collections import deque

from django.conf import settings

from .base import EmailMessageData, SendResult

logger = logging.getLogger("svy.notify.console")
OUTBOX: deque = deque(maxlen=200)  # last messages, development and tests only
NOT_SET_UP = "{} is not set up on this system, so nothing was sent."


def _result(channel: str, record: dict) -> SendResult:
    if not getattr(settings, "NOTIFY_SIMULATE", False):
        logger.warning("%s not sent to %s: no provider set up", channel, record.get("to"))
        return SendResult(ok=False, error=NOT_SET_UP.format(channel), retryable=False)
    OUTBOX.append(record)
    logger.info("%s (simulated) %s", channel, record)
    return SendResult(ok=True, provider_message_id=f"console-{uuid.uuid4().hex[:12]}")


class ConsoleWhatsApp:
    name = "console"

    def send_template(self, to, template, language, params):
        return _result("WhatsApp", {"channel": "whatsapp", "to": to, "template": template, "params": params})


class ConsoleSms:
    name = "console"

    def send(self, to, template_id, text, variables):
        return _result("SMS", {"channel": "sms", "to": to, "text": text})


class ConsoleEmail:
    name = "console"

    def send(self, message: EmailMessageData):
        return _result("Email", {"channel": "email", "to": message.to, "subject": message.subject, "text": message.text})
