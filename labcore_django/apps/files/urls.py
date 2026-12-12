from django.urls import path

from . import views

app_name = "files"
urlpatterns = [
    path("<uuid:pk>/download/", views.staff_download, name="download"),
    path("signed/<str:token>/", views.signed_download, name="signed"),
]
