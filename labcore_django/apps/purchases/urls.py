from django.urls import path

from . import views

app_name = "purchases"
urlpatterns = [
    path("", views.dashboard, name="index"),
    path("payments/", views.PaymentListView.as_view(), name="payments"),
    path("payments/new/", views.payment_new, name="payment_new"),
    path("payments/<uuid:pk>/", views.payment_detail, name="payment"),
    path("payments/<uuid:pk>/apply/", views.payment_apply, name="payment_apply"),
    path("payments/<uuid:pk>/cancel/", views.payment_cancel, name="payment_cancel"),
    path("suppliers/<uuid:pk>/statement/", views.supplier_statement, name="statement"),
    path("bill/new/", views.bill_new, name="new"),
    path("bill/<uuid:pk>/", views.bill_detail, name="bill"),
    path("bill/<uuid:pk>/edit/", views.bill_edit, name="edit"),
    path("bill/<uuid:pk>/post/", views.bill_post, name="post"),
    path("bill/<uuid:pk>/discard/", views.bill_discard, name="discard"),
    path("bill/<uuid:pk>/cancel/", views.bill_cancel, name="cancel"),
    path("bill/<uuid:pk>/return/", views.bill_return, name="return"),
    path("<slug:slug>/", views.BillListView.as_view(), name="list"),
]
