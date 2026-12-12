from django.urls import path

from . import views

app_name = "cash_bank"
urlpatterns = [
    path("", views.dashboard, name="index"),
    path("accounts/<uuid:pk>/", views.statement, name="statement"),
    path("transfers/", views.transfers, name="transfers"),
    path("transfers/<uuid:pk>/cancel/", views.transfer_cancel, name="transfer_cancel"),
    path("opening-balances/", views.openings, name="openings"),
    path("cheques/", views.cheques, name="cheques"),
]
