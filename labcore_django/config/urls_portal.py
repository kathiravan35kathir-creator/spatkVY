"""URLs for portal.<domain>. No staff URL exists in this process."""
from django.urls import include, path

from apps.billing import public_views as billing_public
from apps.portal import views

urlpatterns = [
    path("", views.home, name="portal-home"),
    path("healthz", views.healthz),
    path("f/", include("apps.intake.urls_public")),
    path("files/", include("apps.files.urls_portal")),
    path("i/<str:token>/", billing_public.shared_document, name="shared-document"),
]
handler404 = "apps.core.views.custom_404"
