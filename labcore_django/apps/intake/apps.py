from django.apps import AppConfig


class IntakeConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.intake"
    verbose_name = "Sample intake"

    def ready(self):
        from apps.core import signals
        from .models import FormLink, Sample, SampleRequest
        signals.register(FormLink, SampleRequest, Sample)
