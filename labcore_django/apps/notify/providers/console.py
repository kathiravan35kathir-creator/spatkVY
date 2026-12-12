"""Development/test provider: writes messages to the log and an in-memory outbox."""
import logging
import uuid

from .base import EmailMessageData, SendResult

logger = logging.getLogger("svy.notify.console")
OUTBOX: list[dict] = []  # tests inspect this


class ConsoleWhatsApp:
    name = "console"

    def send_template(self, to, template, language, params):
        OUTBOX.append({"channel": "whatsapp", "to": to, "template": template, "params": params})
        logger.info("WhatsApp to %s template=%s params=%s", to, template, params)
        return SendResult(ok=True, provider_message_id=f"console-{uuid.uuid4().hex[:12]}")


class ConsoleSms:
    name = "console"

    def send(self, to, template_id, text, variables):
        OUTBOX.append({"channel": "sms", "to": to, "text": text})
        logger.info("SMS to %s: %s", to, text)
        return SendResult(ok=True, provider_message_id=f"console-{uuid.uuid4().hex[:12]}")


class ConsoleEmail:
    name = "console"

    def send(self, message: EmailMessageData):
        OUTBOX.append({"channel": "email", "to": message.to, "subject": message.subject, "text": message.text})
        logger.info("Email to %s: %s\n%s", message.to, message.subject, message.text)
        return SendResult(ok=True, provider_message_id=f"console-{uuid.uuid4().hex[:12]}")
