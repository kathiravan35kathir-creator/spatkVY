from django.urls import path
from django.views.generic import RedirectView

from . import views

app_name = "expenses"
urlpatterns = [
    path("", RedirectView.as_view(pattern_name="expenses:list", permanent=False), {"slug": "expenses"}, name="index"),
    path("categories/", views.categories, name="categories"),
    path("entry/<uuid:pk>/", views.entry_detail, name="detail"),
    path("entry/<uuid:pk>/cancel/", views.entry_cancel, name="cancel"),
    path("<slug:slug>/", views.ExpenseListView.as_view(), name="list"),
    path("<slug:slug>/new/", views.entry_new, name="new"),
]
