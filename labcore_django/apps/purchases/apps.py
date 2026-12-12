from django.apps import AppConfig


class PurchasesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.purchases"
    verbose_name = "Purchases"

    def ready(self):
        from apps.core import signals
        from .models import Bill, SupplierPayment
        signals.register(Bill, SupplierPayment)
