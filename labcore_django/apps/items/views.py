from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views.generic import CreateView, DetailView, ListView, UpdateView, View
from apps.core.exports import ExcelExportMixin

from .forms import ItemForm
from .models import Item

class ItemQuerysetMixin:
    def get_queryset(self): return Item.objects.filter(is_deleted=False)

class ItemListView(PermissionRequiredMixin, ExcelExportMixin, ItemQuerysetMixin, ListView):
    export_filename = "items"
    export_headers = ["SKU", "Name", "Type", "Category", "HSN/SAC", "Unit", "GST %", "Sale price", "Purchase price", "Opening stock", "Reorder level", "Active"]
    def export_rows(self, queryset):
        for i in queryset:
            yield [i.sku, i.name, i.get_item_type_display(), i.category, i.hsn_sac, i.get_unit_display(), i.tax_rate, i.sale_price, i.purchase_price, i.opening_stock, i.reorder_level, i.is_active]
    permission_required = "items.view_item"; template_name = "items/item_list.html"; context_object_name = "items"; paginate_by = 20
    def get_queryset(self):
        queryset = super().get_queryset(); query = self.request.GET.get("q", "").strip(); item_type = self.request.GET.get("type", "")
        if query: queryset = queryset.filter(Q(name__icontains=query) | Q(sku__icontains=query) | Q(category__icontains=query) | Q(hsn_sac__icontains=query))
        if item_type: queryset = queryset.filter(item_type=item_type)
        return queryset
    def get_context_data(self, **kwargs): return {**super().get_context_data(**kwargs), "page_title": "Items & Services", "active_module": "items", "item_types": Item.ItemType.choices}

class ItemCreateView(PermissionRequiredMixin, CreateView):
    permission_required = "items.add_item"; model = Item; form_class = ItemForm; template_name = "items/item_form.html"
    def form_valid(self, form):
        form.instance.created_by = self.request.user; form.instance.updated_by = self.request.user; messages.success(self.request, "Item or service created successfully."); return super().form_valid(form)
    def get_success_url(self): return reverse_lazy("items:detail", kwargs={"pk": self.object.pk})
    def get_context_data(self, **kwargs): return {**super().get_context_data(**kwargs), "page_title": "Add Item or Service", "active_module": "items", "form_mode": "Create"}

class ItemDetailView(PermissionRequiredMixin, ItemQuerysetMixin, DetailView):
    permission_required = "items.view_item"; template_name = "items/item_detail.html"; context_object_name = "item"
    def get_context_data(self, **kwargs): return {**super().get_context_data(**kwargs), "page_title": self.object.name, "active_module": "items"}

class ItemUpdateView(PermissionRequiredMixin, ItemQuerysetMixin, UpdateView):
    permission_required = "items.change_item"; form_class = ItemForm; template_name = "items/item_form.html"
    def form_valid(self, form):
        form.instance.updated_by = self.request.user; messages.success(self.request, "Item or service updated successfully."); return super().form_valid(form)
    def get_success_url(self): return reverse_lazy("items:detail", kwargs={"pk": self.object.pk})
    def get_context_data(self, **kwargs): return {**super().get_context_data(**kwargs), "page_title": "Edit Item or Service", "active_module": "items", "form_mode": "Update"}

class ItemDeleteView(PermissionRequiredMixin, ItemQuerysetMixin, View):
    permission_required = "items.delete_item"
    def post(self, request, pk):
        item = get_object_or_404(self.get_queryset(), pk=pk); item.is_deleted = True; item.is_active = False; item.updated_by = request.user; item.save(update_fields=["is_deleted", "is_active", "updated_by", "updated_at"])
        messages.success(request, "Item or service archived successfully."); return redirect("items:index")
