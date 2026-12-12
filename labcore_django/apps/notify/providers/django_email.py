"""Email through Django's SMTP backend (Amazon SES SMTP, Brevo SMTP, any SMTP relay)."""
from django.core.mail import EmailMultiAlternatives
from django.conf import settings

from .base import EmailMessageData, SendResult


class DjangoEmail:
    name = "smtp"

    def send(self, message: EmailMessageData):
        email = EmailMultiAlternatives(message.subject, message.text, settings.DEFAULT_FROM_EMAIL, [message.to])
        email.attach_alternative(message.html, "text/html")
        for filename, content, mimetype in message.attachments:
            email.attach(filename, content, mimetype)
        try:
            email.send(fail_silently=False)
        except Exception as error:  # SMTP errors vary by provider
            return SendResult(ok=False, error=str(error)[:500])
        return SendResult(ok=True)
