from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db.models import Q, Sum
from decimal import Decimal
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView
from apps.core.exports import ExcelExportMixin

from .forms import PartyForm
from .models import Party

class PartyQuerysetMixin:
    def get_queryset(self): return Party.objects.filter(is_deleted=False)

class PartyListView(PermissionRequiredMixin, ExcelExportMixin, PartyQuerysetMixin, ListView):
    export_filename = "parties"
    export_headers = ["Code", "Name", "Type", "Phone", "Email", "Company", "GSTIN", "Opening balance", "Balance type", "Credit limit", "City", "State", "Active"]
    def export_rows(self, queryset):
        for p in queryset:
            yield [p.party_code, p.party_name, p.get_party_type_display(), p.phone_number, p.email, p.company_name, p.gst_number, p.opening_balance, p.get_balance_type_display(), p.credit_limit, p.billing_city, p.billing_state, p.is_active]
    permission_required = "parties.view_party"; template_name = "parties/party_list.html"; context_object_name = "parties"; paginate_by = 10
    def get_queryset(self):
        queryset = super().get_queryset(); query = self.request.GET.get("q", "").strip(); party_type = self.request.GET.get("type", ""); balance_type = self.request.GET.get("balance", ""); status = self.request.GET.get("status", "")
        if query: queryset = queryset.filter(Q(party_name__icontains=query) | Q(phone_number__icontains=query) | Q(company_name__icontains=query) | Q(email__icontains=query) | Q(party_code__icontains=query) | Q(gst_number__icontains=query))
        if party_type: queryset = queryset.filter(party_type=party_type)
        if balance_type: queryset = queryset.filter(balance_type=balance_type)
        if status in ("active", "inactive"): queryset = queryset.filter(is_active=status == "active")
        return queryset
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs); base = Party.objects.filter(is_deleted=False)
        receivables = base.filter(balance_type=Party.BalanceType.RECEIVE).aggregate(v=Sum("opening_balance"))["v"] or Decimal("0")
        payables = base.filter(balance_type=Party.BalanceType.PAY).aggregate(v=Sum("opening_balance"))["v"] or Decimal("0")
        context.update({"page_title":"Parties", "active_module":"parties", "party_types":Party.PartyType.choices, "balance_types":Party.BalanceType.choices,
            "summary":{"total":base.count(), "customers":base.filter(party_type__in=[Party.PartyType.CUSTOMER, Party.PartyType.BOTH]).count(), "suppliers":base.filter(party_type__in=[Party.PartyType.SUPPLIER, Party.PartyType.BOTH]).count(), "receivables":receivables, "payables":payables},
            "filters_active": any(self.request.GET.get(k) for k in ("q","type","balance","status"))})
        return context

class PartyCreateView(PermissionRequiredMixin, CreateView):
    permission_required="parties.add_party"; model=Party; form_class=PartyForm; template_name="parties/party_form.html"

    def _next(self):
        """Where to go back after saving, e.g. the purchase bill that needed a supplier. Only paths on this site."""
        url = self.request.POST.get("next") or self.request.GET.get("next") or ""
        return url if url.startswith("/") and url_has_allowed_host_and_scheme(url, allowed_hosts={self.request.get_host()}) else ""

    def get_initial(self):
        initial = super().get_initial()
        if self.request.GET.get("type") in Party.PartyType.values:
            initial["party_type"] = self.request.GET["type"]
        return initial

    def form_valid(self, form):
        form.instance.created_by=self.request.user; form.instance.updated_by=self.request.user
        response = super().form_valid(form)
        messages.success(self.request, "Party created successfully.")
        if self._next():
            joiner = "&" if "?" in self._next() else "?"
            key = "supplier" if self.object.party_type != Party.PartyType.CUSTOMER else "customer"
            return redirect(f"{self._next()}{joiner}{key}={self.object.pk}")
        return response

    def get_context_data(self, **kwargs): return {**super().get_context_data(**kwargs),"page_title":"Add Party","active_module":"parties","form_mode":"Create","next_url":self._next()}

class PartyDetailView(PermissionRequiredMixin, PartyQuerysetMixin, DetailView):
    permission_required="parties.view_party"; template_name="parties/party_detail.html"; context_object_name="party"
    def get_context_data(self, **kwargs): return {**super().get_context_data(**kwargs),"page_title":self.object.party_name,"active_module":"parties","contacts":self.object.contacts.filter(is_deleted=False),"trade":party_trade(self.object,self.request.user)}

def party_trade(party, user):
    """Issued sales invoices and posted purchase bills for this party (drafts and cancelled ones are left out)."""
    from apps.billing.models import Document
    from apps.purchases.models import Bill
    zero=Decimal("0")
    out={"sales":None,"purchases":None}
    if user.has_perm("billing.view_document"):
        out["sales"]=Document.objects.filter(customer=party,doc_type=Document.Type.INVOICE).exclude(status__in=[Document.Status.DRAFT,Document.Status.CANCELLED]).aggregate(t=Sum("total"))["t"] or zero
    if user.has_perm("purchases.view_bill"):
        out["purchases"]=Bill.objects.filter(supplier=party,doc_type=Bill.Type.BILL).exclude(status__in=[Bill.Status.DRAFT,Bill.Status.CANCELLED]).aggregate(t=Sum("total"))["t"] or zero
    return out

class PartyUpdateView(PermissionRequiredMixin, PartyQuerysetMixin, UpdateView):
    permission_required="parties.change_party"; form_class=PartyForm; template_name="parties/party_form.html"
    def form_valid(self, form): form.instance.updated_by=self.request.user; messages.success(self.request,"Party updated successfully."); return super().form_valid(form)
    def get_context_data(self, **kwargs): return {**super().get_context_data(**kwargs),"page_title":"Edit Party","active_module":"parties","form_mode":"Update"}

class PartyStatusView(PermissionRequiredMixin, View):
    permission_required = "parties.change_party"
    activate = False
    def post(self, request, pk):
        party = get_object_or_404(Party, pk=pk, is_deleted=False); party.is_active=self.activate; party.updated_by=request.user; party.save(update_fields=["is_active","updated_by","updated_at"])
        messages.success(request, f"{party.party_name} {'reactivated' if self.activate else 'deactivated'} successfully.")
        return redirect(party.get_absolute_url())

class PartyDeactivateView(PartyStatusView): activate=False
class PartyReactivateView(PartyStatusView): activate=True
