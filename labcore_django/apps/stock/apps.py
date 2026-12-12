from django.apps import AppConfig


class StockConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.stock"
    verbose_name = "Stock"

    def ready(self):
        from apps.core import signals
        from .models import Batch, Godown, SerialNumber
        signals.register(Godown, Batch, SerialNumber)
