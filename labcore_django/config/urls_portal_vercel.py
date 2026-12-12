"""Portal URLs mounted under /portal/ for the Vercel deployment (Vercel does not strip the path prefix)."""
from django.urls import include, path

urlpatterns = [path("portal/", include("config.urls_portal"))]
handler404 = "apps.core.views.custom_404"
