from django.urls import path
from . import views
app_name = "items"
urlpatterns = [
    path("", views.ItemListView.as_view(), name="index"),
    path("add/", views.ItemCreateView.as_view(), name="add"),
    path("<uuid:pk>/", views.ItemDetailView.as_view(), name="detail"),
    path("<uuid:pk>/edit/", views.ItemUpdateView.as_view(), name="edit"),
    path("<uuid:pk>/delete/", views.ItemDeleteView.as_view(), name="delete"),
]
