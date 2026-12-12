from decimal import Decimal

from django import forms
from django.forms import formset_factory
from django.utils import timezone

from apps.items.models import Item
from apps.ledger.models import Account
from apps.parties.models import Party

from .models import Document, Payment

ZERO = Decimal("0")


def customers():
    return Party.objects.filter(is_deleted=False, is_active=True, party_type__in=[Party.PartyType.CUSTOMER, Party.PartyType.BOTH]).order_by("party_name")


class DocumentForm(forms.Form):
    customer = forms.ModelChoiceField(queryset=Party.objects.none(), empty_label="Choose a customer…")
    date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    due_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    customer_reference = forms.CharField(label="Customer PO / reference", max_length=120, required=False)
    price_includes_tax = forms.BooleanField(label="Rates include GST", required=False)
    bill_discount = forms.DecimalField(label="Discount on bill (₹)", required=False, min_value=0, max_digits=14, decimal_places=2)
    notes = forms.CharField(required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2}))
    terms = forms.CharField(required=False, max_length=4000, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, doc_type=None, lock_customer=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = customers()
        if lock_customer:
            self.fields["customer"].disabled = True
        if doc_type != Document.Type.INVOICE:
            del self.fields["due_date"]


class LineForm(forms.Form):
    item = forms.ModelChoiceField(queryset=Item.objects.none(), required=False, empty_label="— free text —")
    description = forms.CharField(max_length=300)
    sac_hsn = forms.CharField(label="SAC/HSN", max_length=12, required=False)
    qty = forms.DecimalField(min_value=Decimal("0.001"), max_digits=14, decimal_places=3, initial=1)
    unit = forms.CharField(max_length=12, initial="nos", required=False)
    rate = forms.DecimalField(min_value=0, max_digits=14, decimal_places=2)
    discount_pct = forms.DecimalField(label="Disc %", required=False, min_value=0, max_value=100, max_digits=5, decimal_places=2)
    gst_rate = forms.TypedChoiceField(label="GST", coerce=Decimal, choices=[(str(r), f"{r}%") for r in ("0", "5", "12", "18", "28")], initial="18")
    test_job = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["item"].queryset = Item.objects.filter(is_deleted=False, is_active=True).order_by("name")


LineFormSet = formset_factory(LineForm, extra=0, min_num=1, validate_min=True, max_num=200)


class CancelForm(forms.Form):
    reason = forms.CharField(max_length=200)


class PaymentForm(forms.Form):
    customer = forms.ModelChoiceField(queryset=Party.objects.none(), empty_label="Choose a customer…")
    date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    mode = forms.ChoiceField(choices=Payment.Mode.choices)
    account = forms.ModelChoiceField(queryset=Account.objects.none(), label="Received into")
    amount = forms.DecimalField(label="Amount received (₹)", min_value=0, max_digits=14, decimal_places=2)
    tds_amount = forms.DecimalField(label="TDS deducted (₹)", required=False, min_value=0, max_digits=14, decimal_places=2)
    reference = forms.CharField(label="UPI / UTR / transaction no.", max_length=60, required=False)
    cheque_no = forms.CharField(max_length=20, required=False)
    cheque_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    notes = forms.CharField(required=False, max_length=1000, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, lock_customer=False, **kwargs):
        super().__init__(*args, **kwargs)
        from .services import money_accounts
        self.fields["customer"].queryset = customers()
        self.fields["account"].queryset = money_accounts()
        self.fields["date"].initial = timezone.localdate()
        if lock_customer:
            self.fields["customer"].disabled = True

    def clean(self):
        data = super().clean()
        if data.get("mode") == Payment.Mode.CHEQUE and not data.get("cheque_no"):
            self.add_error("cheque_no", "Enter the cheque number.")
        if data.get("mode") == Payment.Mode.CASH and data.get("account") and data["account"].kind != Account.Kind.CASH:
            self.add_error("account", "Cash goes into a cash account.")
        return data


class ApplyAdvanceForm(forms.Form):
    document = forms.ModelChoiceField(queryset=Document.objects.none(), label="Invoice")
    amount = forms.DecimalField(min_value=Decimal("0.01"), max_digits=14, decimal_places=2)

    def __init__(self, *args, customer=None, **kwargs):
        super().__init__(*args, **kwargs)
        from .services import open_invoices
        self.fields["document"].queryset = open_invoices(customer) if customer else Document.objects.none()


class BankAccountForm(forms.ModelForm):
    class Meta:
        model = Account
        fields = ["name", "bank_name", "account_number", "ifsc"]

    def save(self, commit=True):
        account = super().save(commit=False)
        account.group, account.kind = Account.Group.ASSET, Account.Kind.BANK
        used = set(Account.objects.filter(code__gte="1011", code__lte="1099").values_list("code", flat=True))
        free = next((str(c) for c in range(1011, 1100) if str(c) not in used), None)
        if free is None:
            raise forms.ValidationError("No more bank account codes are free (1011–1099).")
        account.code = free
        if commit:
            account.save()
        return account
