from django.urls import path

from . import views

app_name = "integrations"
urlpatterns = [
    path("", views.index, name="index"),
    path("test-email/", views.test_email, name="test_email"),
    path("doc/<uuid:pk>/payment-link/", views.link_create, name="link_create"),
    path("link/<uuid:pk>/cancel/", views.link_cancel, name="link_cancel"),
    path("test-pay/<str:ref>/", views.test_pay, name="test_pay"),
    path("doc/<uuid:pk>/e-invoice/", views.einvoice_create, name="einvoice_create"),
    path("e-invoice/<uuid:pk>/cancel/", views.einvoice_cancel, name="einvoice_cancel"),
    path("doc/<uuid:pk>/e-way-bill/", views.eway_create, name="eway_create"),
    path("e-way-bill/<uuid:pk>/cancel/", views.eway_cancel, name="eway_cancel"),
    path("webhooks/<str:provider>/", views.webhook, name="webhook"),
]
