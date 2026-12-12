from django.urls import path

from . import views

app_name = "forms_builder"
urlpatterns = [
    path("", views.TestTypeListView.as_view(), name="index"),
    path("new/", views.TestTypeCreateView.as_view(), name="add"),
    path("<uuid:pk>/", views.testtype_detail, name="detail"),
    path("<uuid:pk>/edit/", views.TestTypeUpdateView.as_view(), name="edit"),
    path("<uuid:pk>/preview/", views.preview, name="preview"),
    path("<uuid:pk>/publish/", views.publish, name="publish"),
    path("<uuid:pk>/fields/new/", views.field_edit, name="field_add"),
    path("<uuid:pk>/fields/<uuid:field_pk>/", views.field_edit, name="field_edit"),
    path("<uuid:pk>/fields/<uuid:field_pk>/delete/", views.field_delete, name="field_delete"),
    path("<uuid:pk>/fields/<uuid:field_pk>/move/<str:direction>/", views.field_move, name="field_move"),
]
