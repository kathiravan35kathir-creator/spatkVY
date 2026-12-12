from django.urls import path

from . import views

app_name = "tools"
urlpatterns = [
    path("", views.index, name="index"),
    path("reminders/run/", views.reminders_run, name="reminders_run"),
    path("recurring/new/<uuid:doc>/", views.recurring_new, name="recurring_new"),
    path("recurring/<uuid:pk>/toggle/", views.recurring_toggle, name="recurring_toggle"),
    path("recurring/run/", views.recurring_run, name="recurring_run"),
    path("import/<str:kind>/", views.import_upload, name="import"),
    path("import/<str:kind>/confirm/", views.import_confirm, name="import_confirm"),
    path("import/<str:kind>/template.xlsx", views.import_template, name="import_template"),
    path("tally.xml", views.tally, name="tally"),
]
