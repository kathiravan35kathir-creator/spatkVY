from django.urls import path

from . import views

app_name = "stock"
urlpatterns = [
    path("", views.dashboard, name="index"),
    path("item/<uuid:pk>/", views.item_card, name="item"),
    path("item/<uuid:pk>/barcode.svg", views.barcode_svg, name="barcode"),
    path("adjust/", views.adjust, name="adjust"),
    path("transfer/", views.transfer, name="transfer"),
    path("godowns/", views.godowns, name="godowns"),
    path("batches/", views.batches, name="batches"),
    path("batches/<uuid:pk>/", views.batch_edit, name="batch"),
    path("serials/", views.serials, name="serials"),
    path("opening/", views.openings, name="openings"),
    path("labels/", views.labels, name="labels"),
    path("lookup/", views.lookup, name="lookup"),
    path("pos/", views.pos, name="pos"),
    path("receipt/<uuid:pk>/", views.thermal, name="thermal"),
]
