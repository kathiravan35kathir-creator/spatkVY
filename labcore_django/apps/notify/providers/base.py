"""Provider interfaces. Swap providers with WHATSAPP_PROVIDER / SMS_PROVIDER / EMAIL_PROVIDER."""
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class SendResult:
    ok: bool
    provider_message_id: str = ""
    error: str = ""
    retryable: bool = True


@dataclass
class EmailMessageData:
    to: str
    subject: str
    html: str
    text: str
    attachments: list = field(default_factory=list)  # (filename, bytes, mimetype)


class WhatsAppProvider(Protocol):
    name: str

    def send_template(self, to: str, template: str, language: str, params: list[str]) -> SendResult: ...


class SmsProvider(Protocol):
    name: str

    def send(self, to: str, template_id: str, text: str, variables: dict) -> SendResult: ...


class EmailProvider(Protocol):
    name: str

    def send(self, message: EmailMessageData) -> SendResult: ...
