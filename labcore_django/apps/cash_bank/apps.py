from django.apps import AppConfig


class CashBankConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.cash_bank"
    verbose_name = "Cash and bank"

    def ready(self):
        from apps.core import signals
        from .models import OpeningBalance, Transfer
        signals.register(Transfer, OpeningBalance)
