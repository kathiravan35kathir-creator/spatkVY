from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"

    def ready(self):
        from django.contrib.auth import get_user_model
        from apps.items.models import Item
        from apps.parties.models import Party
        from . import signals
        from django.db.models.signals import post_migrate
        from .models import CompanyProfile, ensure_builtin_templates
        signals.register(Party, Item, CompanyProfile, get_user_model())
        post_migrate.connect(ensure_builtin_templates, sender=self, dispatch_uid="svy-builtin-templates")
