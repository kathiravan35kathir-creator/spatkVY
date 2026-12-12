from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"
    verbose_name = "Staff accounts"

    def ready(self):
        from django.db.models.signals import post_migrate
        from . import roles, signals  # noqa: F401  (signals registers login audit handlers)
        post_migrate.connect(roles.sync_roles_after_migrate, dispatch_uid="svy-sync-roles")
