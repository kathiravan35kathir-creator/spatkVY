from django import forms
from .models import Party

class PartyForm(forms.ModelForm):
    class Meta:
        model = Party
        fields = ["party_name", "party_type", "customer_category", "phone_number", "alternate_phone", "email", "contact_person", "company_name", "display_name", "party_code", "gst_registered", "gst_number", "pan_number", "business_type", "opening_balance", "balance_type", "credit_limit", "billing_address_line_1", "billing_address_line_2", "billing_city", "billing_state", "billing_pincode", "billing_country", "state_code", "credit_days", "shipping_same_as_billing", "shipping_address_line_1", "shipping_address_line_2", "shipping_city", "shipping_state", "shipping_pincode", "shipping_country", "notes", "is_active"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3}), "party_code": forms.TextInput(attrs={"placeholder": "Auto-generated if blank"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("shipping_address_line_1", "shipping_address_line_2", "shipping_city", "shipping_state", "shipping_pincode", "shipping_country"):
            self.fields[name].required = False
        self.fields["customer_category"].required = False

    def clean_customer_category(self):
        return self.cleaned_data.get("customer_category") or Party.CustomerCategory.INDUSTRY

    def _normalise_phone(self, field):
        value = "".join(filter(str.isdigit, self.cleaned_data.get(field, "")))
        if len(value) == 12 and value.startswith("91"): value = value[2:]
        return value
    def clean_phone_number(self): return self._normalise_phone("phone_number")
    def clean_alternate_phone(self): return self._normalise_phone("alternate_phone")
    def clean_gst_number(self): return self.cleaned_data.get("gst_number", "").strip().upper()
    def clean_pan_number(self): return self.cleaned_data.get("pan_number", "").strip().upper()
    def clean_party_code(self): return self.cleaned_data.get("party_code", "").strip().upper()
    def clean(self):
        cleaned = super().clean()
        if cleaned.get("alternate_phone") and cleaned.get("alternate_phone") == cleaned.get("phone_number"):
            self.add_error("alternate_phone", "Alternate phone must be different from the primary phone.")
        if cleaned.get("gst_registered") and not cleaned.get("gst_number"):
            self.add_error("gst_number", "GST number is required for a GST-registered party.")
        if not cleaned.get("gst_registered"): cleaned["gst_number"] = ""
        for prefix in ("billing", "shipping"):
            country = cleaned.get(f"{prefix}_country", "").strip().lower()
            pincode = cleaned.get(f"{prefix}_pincode", "").strip()
            if pincode and country == "india" and (len(pincode) != 6 or not pincode.isdigit()):
                self.add_error(f"{prefix}_pincode", "Indian pincode must contain exactly six digits.")
        if cleaned.get("shipping_same_as_billing"):
            for field in ("address_line_1", "address_line_2", "city", "state", "pincode", "country"):
                cleaned[f"shipping_{field}"] = cleaned.get(f"billing_{field}", "")
        return cleaned
