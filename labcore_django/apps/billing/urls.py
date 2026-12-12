from django.urls import path

from . import views

app_name = "billing"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("receipts/", views.PaymentListView.as_view(), name="payments"),
    path("receipts/new/", views.payment_new, name="payment_new"),
    path("receipts/<uuid:pk>/", views.payment_detail, name="payment"),
    path("receipts/<uuid:pk>/pdf/", views.payment_pdf, name="payment_pdf"),
    path("receipts/<uuid:pk>/apply/", views.payment_apply, name="payment_apply"),
    path("receipts/<uuid:pk>/cancel/", views.payment_cancel, name="payment_cancel"),
    path("from-request/<uuid:pk>/", views.from_request, name="from_request"),
    path("books/", views.books_settings, name="books"),
    path("doc/<uuid:pk>/", views.document_detail, name="doc"),
    path("doc/<uuid:pk>/edit/", views.document_edit, name="edit"),
    path("doc/<uuid:pk>/issue/", views.document_issue, name="issue"),
    path("doc/<uuid:pk>/discard/", views.document_discard, name="discard"),
    path("doc/<uuid:pk>/cancel/", views.document_cancel, name="cancel"),
    path("doc/<uuid:pk>/convert/<str:to>/", views.document_convert, name="convert"),
    path("doc/<uuid:pk>/credit-note/", views.credit_note_new, name="credit_note"),
    path("doc/<uuid:pk>/pdf/", views.document_pdf, name="pdf"),
    path("doc/<uuid:pk>/share/", views.document_share, name="share"),
    path("<slug:slug>/", views.DocumentListView.as_view(), name="list"),
    path("<slug:slug>/new/", views.document_new, name="new"),
]
