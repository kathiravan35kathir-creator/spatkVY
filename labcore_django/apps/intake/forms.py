from django import forms
from django.core.validators import RegexValidator

from apps.forms_builder.models import TestType
from apps.parties.models import Party

mobile_validator = RegexValidator(r"^[6-9][0-9]{9}$", "Enter a valid 10-digit Indian mobile number.")


def normalise_mobile(value: str) -> str:
    digits = "".join(ch for ch in value or "" if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


class SendFormLinkForm(forms.Form):
    customer = forms.ModelChoiceField(queryset=Party.objects.none(), required=False, empty_label="— New customer —",
                                      help_text="Pick an existing customer, or leave as New and type the name below")
    customer_name = forms.CharField(label="New customer / company name", max_length=180, required=False)
    contact_name = forms.CharField(label="Contact person", max_length=120)
    mobile = forms.CharField(label="Mobile (WhatsApp)", max_length=16)
    email = forms.EmailField(required=False)
    test_types = forms.ModelMultipleChoiceField(queryset=TestType.objects.none(), widget=forms.CheckboxSelectMultiple,
                                                label="Test forms to send")
    allow_add_forms = forms.BooleanField(required=False, initial=True, label="Customer may add other tests")
    hours = forms.IntegerField(label="Link valid for (hours)", min_value=1, max_value=24 * 14)

    def __init__(self, *args, default_hours=72, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = Party.objects.filter(is_deleted=False, is_active=True, party_type__in=[Party.PartyType.CUSTOMER, Party.PartyType.BOTH]).order_by("party_name")
        self.fields["test_types"].queryset = TestType.objects.filter(is_deleted=False, is_active=True, current_version__gt=0)
        self.fields["hours"].initial = default_hours

    def clean_mobile(self):
        mobile = normalise_mobile(self.cleaned_data["mobile"])
        mobile_validator(mobile)
        return mobile

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("customer") and not (cleaned.get("customer_name") or "").strip():
            self.add_error("customer_name", "Enter the customer name, or choose an existing customer.")
        return cleaned


class InwardForm(forms.Form):
    """Reception: who the parcel is from, plus its condition and where it is kept. Samples and tests come as blocks."""
    customer = forms.ModelChoiceField(queryset=Party.objects.none(), required=False, empty_label="— New customer —",
                                      help_text="Pick an existing customer, or leave as New and type the name below")
    customer_name = forms.CharField(label="New customer / company name", max_length=180, required=False)
    contact_name = forms.CharField(label="Contact person", max_length=120, required=False)
    mobile = forms.CharField(label="Mobile", max_length=16, required=False,
                             help_text="Needed for a new customer. For an existing one, blank uses their main contact.")
    email = forms.EmailField(required=False)
    reference = forms.CharField(label="Customer reference / courier no.", max_length=120, required=False)
    condition = forms.CharField(label="Condition on arrival", max_length=200, required=False,
                                widget=forms.TextInput(attrs={"placeholder": "e.g. Sealed, good condition"}))
    location = forms.CharField(label="Kept at", max_length=80, required=False, widget=forms.TextInput(attrs={"placeholder": "e.g. Shelf A2, fridge 1"}))
    notes = forms.CharField(label="Remarks", max_length=2000, required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = Party.objects.filter(is_deleted=False, is_active=True, party_type__in=[Party.PartyType.CUSTOMER, Party.PartyType.BOTH]).order_by("party_name")

    def clean_mobile(self):
        raw = self.cleaned_data.get("mobile", "").strip()
        if not raw:
            return ""
        mobile = normalise_mobile(raw)
        mobile_validator(mobile)
        return mobile

    def clean(self):
        cleaned = super().clean()
        customer = cleaned.get("customer")
        if customer is None:
            if not (cleaned.get("customer_name") or "").strip():
                self.add_error("customer_name", "Enter the customer name, or choose an existing customer.")
            if not (cleaned.get("contact_name") or "").strip():
                self.add_error("contact_name", "Enter a contact person for the new customer.")
            if not cleaned.get("mobile") and "mobile" not in self.errors:
                self.add_error("mobile", "Enter a mobile number for the new customer.")
        elif not cleaned.get("mobile") and not customer.contacts.filter(is_deleted=False).exists():
            self.add_error("mobile", "This customer has no contact yet. Enter a contact person and mobile.")
        return cleaned


class ReceiveSampleForm(forms.Form):
    condition = forms.CharField(label="Condition on receipt", max_length=200, required=False, widget=forms.TextInput(attrs={"placeholder": "e.g. Good, 3 cubes intact"}))
    location = forms.CharField(label="Storage location", max_length=80, required=False, widget=forms.TextInput(attrs={"placeholder": "e.g. Curing tank 2"}))
