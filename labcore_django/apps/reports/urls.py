from django.urls import path

from . import views

app_name = "reports"
urlpatterns = [
    path("", views.index, name="index"),
    path("profit-and-loss/", views.profit_loss, name="profit_loss"),
    path("balance-sheet/", views.balance_sheet, name="balance_sheet"),
    path("purchase-register/", views.purchase_register, name="purchase_register"),
    path("sales-register/", views.sales_register, name="sales_register"),
    path("gstr-1/", views.gstr1, name="gstr1"),
    path("gstr-3b/", views.gstr3b, name="gstr3b"),
    path("hsn/", views.hsn, name="hsn"),
    path("outstanding/", views.outstanding, name="outstanding"),
    path("ledger/", views.party_ledger, name="party_ledger_pick"),
    path("ledger/<uuid:pk>/", views.party_ledger, name="party_ledger"),
    path("day-book/", views.day_book, name="day_book"),
    path("trial-balance/", views.trial_balance, name="trial_balance"),
]
