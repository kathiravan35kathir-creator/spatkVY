from django.apps import AppConfig


class LedgerConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.ledger"
    verbose_name = "Ledger"

    def ready(self):
        from apps.core import signals
        from .models import Account, FinancialYear
        signals.register(Account, FinancialYear)
