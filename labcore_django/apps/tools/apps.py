from django.apps import AppConfig


class ToolsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.tools"
    verbose_name = "Automation and data tools"

    def ready(self):
        from apps.core import signals
        from .models import RecurringInvoice
        signals.register(RecurringInvoice)
