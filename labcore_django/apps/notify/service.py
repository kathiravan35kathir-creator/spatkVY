"""notify.send(): queue a message on WhatsApp and/or email, with SMS fallback for WhatsApp."""
from django.db import transaction

from .models import MessageLog


def e164(mobile: str) -> str:
    digits = "".join(ch for ch in mobile if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits
    return "+" + digits


def send(template_key: str, *, mobile: str = "", email: str = "", context: dict, customer=None,
         related=None, channels=("whatsapp", "email")) -> list[MessageLog]:
    """Create one MessageLog per channel and dispatch after the current transaction commits."""
    logs = []
    related_type = f"{related._meta.app_label}.{related._meta.model_name}" if related is not None else ""
    related_id = str(related.pk) if related is not None else ""
    targets = {"whatsapp": e164(mobile) if mobile else "", "sms": e164(mobile) if mobile else "", "email": email}
    for channel in channels:
        to = targets.get(channel)
        if not to:
            continue
        logs.append(MessageLog.objects.create(customer=customer, channel=channel, template_key=template_key, to_address=to,
                                              context=context, related_type=related_type, related_id=related_id))
    from .tasks import deliver
    for log in logs:
        transaction.on_commit(lambda pk=log.pk: deliver.delay(str(pk)))
    return logs
