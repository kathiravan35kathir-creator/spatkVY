from django.conf import settings

from .console import ConsoleEmail, ConsoleSms, ConsoleWhatsApp
from .django_email import DjangoEmail
from .meta import MetaCloudWhatsApp
from .msg91 import Msg91Sms

WHATSAPP = {"console": ConsoleWhatsApp, "meta": MetaCloudWhatsApp}
SMS = {"console": ConsoleSms, "msg91": Msg91Sms}
EMAIL = {"console": ConsoleEmail, "django": DjangoEmail, "smtp": DjangoEmail}


LABELS = {"whatsapp": "WhatsApp", "sms": "SMS", "email": "Email"}


def is_live(channel: str) -> bool:
    """True when messages on this channel really leave the system (or are simulated in development/tests)."""
    if getattr(settings, "NOTIFY_SIMULATE", False):
        return True
    provider = {"whatsapp": settings.WHATSAPP_PROVIDER, "sms": settings.SMS_PROVIDER, "email": settings.EMAIL_PROVIDER}[channel]
    if provider == "console":
        return False
    if channel == "email" and settings.EMAIL_HOST not in ("localhost", "127.0.0.1"):
        return bool(settings.EMAIL_HOST_USER and settings.EMAIL_HOST_PASSWORD)   # an account is needed to send
    return True


def not_set_up(channels) -> list[str]:
    """Readable names of the channels in `channels` that cannot send yet."""
    return [LABELS[c] for c in channels if not is_live(c)]


def whatsapp():
    return WHATSAPP[settings.WHATSAPP_PROVIDER]()


def sms():
    return SMS[settings.SMS_PROVIDER]()


def email():
    return EMAIL[settings.EMAIL_PROVIDER]()
