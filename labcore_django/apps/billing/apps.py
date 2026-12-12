from django.apps import AppConfig


class BillingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.billing"
    verbose_name = "SparkVy Billing"

    def ready(self):
        from apps.core import signals
        from .models import Document, Payment
        signals.register(Document, Payment)
