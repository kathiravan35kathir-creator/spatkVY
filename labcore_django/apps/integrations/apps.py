from django.apps import AppConfig


class IntegrationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.integrations"
    verbose_name = "Integrations"

    def ready(self):
        from apps.core import signals
        from .models import EInvoice, EWayBill, PaymentLink
        signals.register(PaymentLink, EInvoice, EWayBill)
