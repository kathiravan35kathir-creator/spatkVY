from django.urls import path

from . import public_views

app_name = "intake_public"
urlpatterns = [
    path("done/", public_views.done, name="done"),
    path("<str:token>/", public_views.public_form, name="form"),
]
