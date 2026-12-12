from django.urls import path
from . import views
app_name="parties"
urlpatterns=[path("",views.PartyListView.as_view(),name="index"),path("add/",views.PartyCreateView.as_view(),name="add"),path("<uuid:pk>/",views.PartyDetailView.as_view(),name="detail"),path("<uuid:pk>/edit/",views.PartyUpdateView.as_view(),name="edit"),path("<uuid:pk>/deactivate/",views.PartyDeactivateView.as_view(),name="deactivate"),path("<uuid:pk>/reactivate/",views.PartyReactivateView.as_view(),name="reactivate")]
