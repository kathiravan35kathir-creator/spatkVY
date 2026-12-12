"""/api/v1/ for the desktop app (JWT). /api/schema/ and /api/docs/ need a signed-in staff web session."""
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from . import auth, views

v1 = [
    path("auth/login/", auth.LoginView.as_view(), name="login"),
    path("auth/otp/", auth.OTPView.as_view(), name="otp"),
    path("auth/refresh/", auth.RefreshView.as_view(), name="refresh"),
    path("auth/logout/", auth.LogoutView.as_view(), name="logout"),
    path("auth/pin/setup/", auth.PinSetupView.as_view(), name="pin_setup"),
    path("auth/pin/login/", auth.PinLoginView.as_view(), name="pin_login"),
    path("auth/pin/forget/", auth.PinForgetView.as_view(), name="pin_forget"),
    path("me/", views.MeView.as_view(), name="me"),
    path("lookups/", views.LookupsView.as_view(), name="lookups"),
    path("sync/", views.SyncView.as_view(), name="sync"),
    path("clients/", views.ClientList.as_view(), name="clients"),
    path("clients/<uuid:pk>/", views.ClientDetail.as_view(), name="client"),
    path("clients/<uuid:pk>/contacts/", views.ContactList.as_view(), name="client_contacts"),
    path("clients/<uuid:pk>/ledger/", views.ClientLedger.as_view(), name="client_ledger"),
    path("test-types/", views.TestTypeList.as_view(), name="test_types"),
    path("test-types/<uuid:pk>/", views.TestTypeDetail.as_view(), name="test_type"),
    path("requests/", views.RequestList.as_view(), name="requests"),
    path("requests/register/", views.RegisterSamples.as_view(), name="register"),
    path("requests/<uuid:pk>/", views.RequestDetail.as_view(), name="request"),
    path("form-links/", views.FormLinkCreate.as_view(), name="form_links"),
    path("samples/", views.SampleList.as_view(), name="samples"),
    path("samples/by-code/<str:code>/", views.SampleByCode.as_view(), name="by_code"),
    path("samples/<uuid:pk>/", views.SampleDetail.as_view(), name="sample"),
    path("samples/<uuid:pk>/receive/", views.SampleReceive.as_view(), name="sample_receive"),
    path("tests/", views.JobList.as_view(), name="tests"),
    path("tests/<uuid:pk>/", views.JobDetail.as_view(), name="test"),
    path("tests/<uuid:pk>/status/", views.JobStatus.as_view(), name="test_status"),
    path("tests/<uuid:pk>/results/", views.JobResults.as_view(), name="test_results"),
    path("tests/<uuid:pk>/files/", views.JobAttachments.as_view(), name="test_files"),
    path("tests/<uuid:pk>/assign/", views.JobAssign.as_view(), name="test_assign"),
    path("dashboard/lab/", views.LabDashboard.as_view(), name="lab_dashboard"),
    path("dashboard/live/", views.LiveFeed.as_view(), name="live_feed"),
    path("files/<uuid:pk>/link/", views.FileLink.as_view(), name="file_link"),
]

app_name = "api"
urlpatterns = [
    path("v1/", include(v1)),
    path("schema/", SpectacularAPIView.as_view(authentication_classes=[], permission_classes=[]), name="schema"),
    path("docs/", SpectacularSwaggerView.as_view(url_name="api:schema", authentication_classes=[], permission_classes=[]), name="docs"),
]
