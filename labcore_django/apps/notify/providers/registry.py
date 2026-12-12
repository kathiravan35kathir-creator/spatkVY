from django.conf import settings

from .console import ConsoleEmail, ConsoleSms, ConsoleWhatsApp
from .django_email import DjangoEmail
from .meta import MetaCloudWhatsApp
from .msg91 import Msg91Sms

WHATSAPP = {"console": ConsoleWhatsApp, "meta": MetaCloudWhatsApp}
SMS = {"console": ConsoleSms, "msg91": Msg91Sms}
EMAIL = {"console": ConsoleEmail, "django": DjangoEmail, "smtp": DjangoEmail}


def whatsapp():
    return WHATSAPP[settings.WHATSAPP_PROVIDER]()


def sms():
    return SMS[settings.SMS_PROVIDER]()


def email():
    return EMAIL[settings.EMAIL_PROVIDER]()
