from django.apps import AppConfig


class FormsBuilderConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.forms_builder"
    verbose_name = "Test types and forms"

    def ready(self):
        from apps.core import signals
        from .models import TestField, TestType
        signals.register(TestType, TestField)
