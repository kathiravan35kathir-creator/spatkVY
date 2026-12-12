import re

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db.models import Q
from django.shortcuts import redirect, render
from django.views.generic import ListView

from apps.files.services import save_upload, validate_upload

from .exports import ExcelExportMixin
from .models import AuditLog, CompanyProfile


def custom_404(request, exception):
    return render(request, "404.html", status=404)


def module_placeholder(request, module_name, description, active_module):
    return render(request, "core/module_placeholder.html", {
        "page_title": module_name, "module_name": module_name,
        "module_description": description, "active_module": active_module,
    })


IMAGE_TYPES = ["png", "jpg", "jpeg"]


class CompanyProfileForm(forms.ModelForm):
    logo_upload = forms.FileField(label="Logo", required=False, help_text="PNG or JPG, up to 1 MB. Printed on invoices.")
    signature_upload = forms.FileField(label="Signature", required=False, help_text="PNG or JPG, up to 1 MB. Printed above “Authorised signatory”.")
    remove_logo = forms.BooleanField(label="Remove logo", required=False)
    remove_signature = forms.BooleanField(label="Remove signature", required=False)

    SECTIONS = [
        ("Company", "Name and contact details shown on forms, labels, invoices and messages.",
         ["legal_name", "short_name", "address", "phone", "email", "website"]),
        ("GST", "Regular registration charges GST; composition or unregistered issues a bill of supply.",
         ["gst_type", "gstin", "state_code", "pan"]),
        ("Bank and UPI", "Printed on invoices so customers can pay. The UPI ID becomes a QR code.",
         ["bank_name", "bank_account_name", "bank_account_no", "bank_ifsc", "bank_branch", "upi_id"]),
        ("Invoices", "Numbering and default terms. Invoice designs are under Settings → Templates.",
         ["invoice_prefix", "invoice_due_days", "quotation_valid_days", "default_terms",
          "logo_upload", "remove_logo", "signature_upload", "remove_signature"]),
        ("Laboratory", "Sample IDs, customer form links and where customers send samples.",
         ["sample_prefix", "form_link_hours", "courier_address"]),
    ]

    class Meta:
        model = CompanyProfile
        fields = ["legal_name", "short_name", "address", "phone", "email", "website",
                  "gst_type", "gstin", "state_code", "pan",
                  "bank_name", "bank_account_name", "bank_account_no", "bank_ifsc", "bank_branch", "upi_id",
                  "invoice_prefix", "invoice_due_days", "quotation_valid_days", "default_terms",
                  "sample_prefix", "form_link_hours", "courier_address"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3}), "courier_address": forms.Textarea(attrs={"rows": 3}),
                   "default_terms": forms.Textarea(attrs={"rows": 4})}

    def sections(self):
        return [(title, text, [self[name] for name in names]) for title, text, names in self.SECTIONS]

    def clean_sample_prefix(self):
        value = self.cleaned_data["sample_prefix"].strip().upper()
        if not value.isalnum():
            raise forms.ValidationError("Use letters and digits only.")
        return value

    def clean_invoice_prefix(self):
        value = self.cleaned_data["invoice_prefix"].strip().upper()
        if not value.isalnum():
            raise forms.ValidationError("Use letters and digits only.")
        return value

    def clean_gstin(self):
        return self.cleaned_data["gstin"].strip().upper()

    def clean_pan(self):
        value = self.cleaned_data["pan"].strip().upper()
        if value and not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", value):
            raise forms.ValidationError("PAN looks like ABCDE1234F.")
        return value

    def clean_bank_ifsc(self):
        value = self.cleaned_data["bank_ifsc"].strip().upper()
        if value and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", value):
            raise forms.ValidationError("IFSC looks like HDFC0001234.")
        return value

    def clean_upi_id(self):
        value = self.cleaned_data["upi_id"].strip()
        if value and not re.fullmatch(r"[A-Za-z0-9._-]{2,256}@[A-Za-z]{2,64}", value):
            raise forms.ValidationError("UPI ID looks like name@bank.")
        return value

    def clean(self):
        cd = super().clean()
        gstin, state = cd.get("gstin"), cd.get("state_code")
        if gstin and state and gstin[:2] != state:
            self.add_error("state_code", f"Your GSTIN starts with {gstin[:2]}, so the state must be {gstin[:2]}.")
        if gstin and cd.get("pan") and gstin[2:12] != cd["pan"]:
            self.add_error("pan", "PAN does not match characters 3–12 of the GSTIN.")
        for name in ("logo_upload", "signature_upload"):
            upload = cd.get(name)
            if upload:
                try:
                    validate_upload(upload, IMAGE_TYPES, 1)
                except forms.ValidationError as error:
                    self.add_error(name, error)
        return cd

    def save(self, commit=True, user=None):
        profile = super().save(commit=False)
        for field, upload_name, remove_name in (("logo", "logo_upload", "remove_logo"), ("signature", "signature_upload", "remove_signature")):
            if self.cleaned_data.get(upload_name):
                setattr(profile, field, save_upload(self.cleaned_data[upload_name], customer_id=None, user=user, allowed_ext=IMAGE_TYPES, max_mb=1))
            elif self.cleaned_data.get(remove_name):
                setattr(profile, field, None)
        profile.save()
        return profile


@permission_required("core.change_companyprofile", raise_exception=True)
def company_settings(request):
    profile = CompanyProfile.get()
    form = CompanyProfileForm(request.POST or None, request.FILES or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        form.save(user=request.user)
        messages.success(request, "Company settings saved.")
        return redirect("core:company")
    if profile.gst_type == CompanyProfile.GstType.REGULAR and not profile.gstin:
        messages.warning(request, "GST registration is Regular but no GSTIN is set. Invoices will print without a GSTIN until you add it.")
    return render(request, "core/company_settings.html", {"form": form, "profile": profile, "page_title": "Company settings", "active_module": "company"})


class AuditLogListView(PermissionRequiredMixin, ExcelExportMixin, ListView):
    permission_required = "core.view_auditlog"
    template_name = "core/audit_list.html"
    context_object_name = "entries"
    paginate_by = 50
    export_filename = "audit-log"
    export_headers = ["When", "Actor type", "Actor", "IP", "Action", "Object type", "Object", "Changes"]

    def get_queryset(self):
        qs = AuditLog.objects.all()
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(actor_label__icontains=q) | Q(object_label__icontains=q) | Q(object_type__icontains=q) | Q(object_id=q))
        if self.request.GET.get("action"):
            qs = qs.filter(action=self.request.GET["action"])
        return qs

    def export_rows(self, queryset):
        for e in queryset[:50000]:
            yield [e.at, e.actor_type, e.actor_label, e.ip, e.get_action_display(), e.object_type, e.object_label, str(e.changes)[:2000]]

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "page_title": "Audit log", "active_module": "audit", "actions": AuditLog.Action.choices}
