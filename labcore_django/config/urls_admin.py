"""URLs for admin.<domain> (staff only; every view needs login + OTP + a role permission)."""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from apps.lab import views as lab_views
from apps.portal.views import healthz

admin.site.site_header = "SparkVy – system admin"

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("apps.core.urls")),
    path("healthz", healthz),
    path("api/", include("apps.api.urls")),
    path("search/", lab_views.search, name="search"),
    path("accounts/", include("apps.accounts.urls")),
    path("parties/", include("apps.parties.urls")),
    path("items/", include("apps.items.urls")),
    path("test-types/", include("apps.forms_builder.urls")),
    path("intake/", include("apps.intake.urls")),
    path("lab/", include("apps.lab.urls")),
    path("files/", include("apps.files.urls")),
    path("messages/", include("apps.notify.urls")),
    path("billing/", include("apps.billing.urls")),
    path("reports/", include("apps.reports.urls")),
    # Phase 2b placeholders
    path("purchases/", include("apps.purchases.urls")),
    path("expenses/", include("apps.expenses.urls")),
    path("stock/", include("apps.stock.urls")),
    path("cash-bank/", include("apps.cash_bank.urls")),
    path("integrations/", include("apps.integrations.urls")),
    path("tools/", include("apps.tools.urls")),
]
handler404 = "apps.core.views.custom_404"
