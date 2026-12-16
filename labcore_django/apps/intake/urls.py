from django.urls import path

from . import views

app_name = "intake"
urlpatterns = [
    path("form-links/", views.FormLinkListView.as_view(), name="links"),
    path("form-links/new/", views.send_form_link, name="send"),
    path("form-links/<uuid:pk>/resend/", views.resend_form_link, name="resend"),
    path("form-links/<uuid:pk>/revoke/", views.revoke_form_link, name="revoke"),
    path("requests/", views.RequestListView.as_view(), name="requests"),
    path("requests/<uuid:pk>/", views.request_detail, name="request_detail"),
    path("requests/<uuid:pk>/labels/", views.labels, name="labels"),
    path("samples/<uuid:pk>/receive/", views.receive_sample, name="receive"),
    path("inward/new/", views.inward_new, name="inward_new"),
    path("inward/<uuid:pk>/", views.inward_slip, name="inward_slip"),
    path("inward/", views.InwardRegisterView.as_view(), name="inward_register"),
]
