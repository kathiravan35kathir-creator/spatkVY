from django.urls import path

from . import views

app_name = "notify"
urlpatterns = [path("", views.MessageLogListView.as_view(), name="index")]
