from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _seed(sender, **kwargs):
    from .services import ensure_default_categories
    ensure_default_categories()


class ExpensesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.expenses"
    verbose_name = "Expenses"

    def ready(self):
        from apps.core import signals
        from .models import Expense
        signals.register(Expense)
        post_migrate.connect(_seed, sender=self, dispatch_uid="expenses-default-categories")
