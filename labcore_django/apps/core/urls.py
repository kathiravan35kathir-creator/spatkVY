from django.urls import path

from apps.lab import views as lab_views

from . import template_views as tv
from . import views

app_name = "core"
urlpatterns = [
    path("", lab_views.dashboard, name="dashboard"),
    path("dashboard/live/", lab_views.dashboard_live, name="dashboard_live"),
    path("settings/", tv.settings_home, name="settings"),
    path("settings/company/", views.company_settings, name="company"),
    path("settings/templates/", tv.template_list, name="templates"),
    path("settings/templates/<int:pk>/", tv.template_edit, name="template_edit"),
    path("settings/templates/choose/<slug:kind>/", tv.template_gallery, name="template_gallery"),
    path("settings/templates/<int:pk>/preview/", tv.template_preview, name="template_preview"),
    path("settings/templates/<int:pk>/default/", tv.template_make_default, name="template_default"),
    path("settings/templates/<int:pk>/copy/", tv.template_copy, name="template_copy"),
    path("settings/templates/<int:pk>/reset/", tv.template_reset, name="template_reset"),
    path("settings/templates/<int:pk>/delete/", tv.template_delete, name="template_delete"),
    path("audit/", views.AuditLogListView.as_view(), name="audit"),
]
