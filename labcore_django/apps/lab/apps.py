from django.apps import AppConfig


class LabConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.lab"
    verbose_name = "Analysis tracker"

    def ready(self):
        from apps.core import signals
        from .models import TestJobAttachment
        signals.register(TestJobAttachment)  # TestJob changes are audited by services.py with full context
