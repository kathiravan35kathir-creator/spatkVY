from decimal import Decimal

from django import forms
from django.forms import formset_factory
from django.utils import timezone

from apps.billing.forms import LineForm as SalesLineForm
from apps.ledger.models import Account
from apps.parties.models import Party

from .models import Bill, SupplierPayment


def suppliers():
    return Party.objects.filter(is_deleted=False, is_active=True,
                                party_type__in=[Party.PartyType.SUPPLIER, Party.PartyType.BOTH]).order_by("party_name")


class BillForm(forms.Form):
    supplier = forms.ModelChoiceField(queryset=Party.objects.none(), empty_label="Choose a supplier…")
    supplier_invoice_no = forms.CharField(label="Supplier's bill no.", max_length=40, required=False)
    date = forms.DateField(label="Bill date", widget=forms.DateInput(attrs={"type": "date"}))
    due_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}),
                               help_text="Blank = supplier's credit days, or 30 days")
    price_includes_tax = forms.BooleanField(label="Rates include GST", required=False)
    reverse_charge = forms.BooleanField(label="Reverse charge (we pay the GST)", required=False)
    itc_eligible = forms.BooleanField(label="Claim input tax credit", required=False, initial=True)
    bill_discount = forms.DecimalField(label="Discount on bill (₹)", required=False, min_value=0, max_digits=14, decimal_places=2)
    reason = forms.CharField(label="Reason for return", max_length=200, required=False)
    notes = forms.CharField(required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, doc_type=Bill.Type.BILL, lock_supplier=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = suppliers()
        if lock_supplier:
            self.fields["supplier"].disabled = True
        if doc_type == Bill.Type.RETURN:
            for name in ("supplier_invoice_no", "due_date", "reverse_charge", "itc_eligible", "price_includes_tax"):
                del self.fields[name]
            self.fields["date"].label = "Return date"
        else:
            del self.fields["reason"]


class LineForm(SalesLineForm):
    test_job = None  # purchases have no lab jobs

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields.pop("test_job", None)


LineFormSet = formset_factory(LineForm, extra=0, min_num=1, validate_min=True, max_num=200)


class CancelForm(forms.Form):
    reason = forms.CharField(max_length=200)


class PaymentForm(forms.Form):
    supplier = forms.ModelChoiceField(queryset=Party.objects.none(), empty_label="Choose a supplier…")
    date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    mode = forms.ChoiceField(choices=SupplierPayment.Mode.choices)
    account = forms.ModelChoiceField(queryset=Account.objects.none(), label="Paid from")
    amount = forms.DecimalField(label="Amount paid (₹)", min_value=0, max_digits=14, decimal_places=2)
    tds_amount = forms.DecimalField(label="TDS we deducted (₹)", required=False, min_value=0, max_digits=14, decimal_places=2)
    reference = forms.CharField(label="UPI / UTR / transaction no.", max_length=60, required=False)
    cheque_no = forms.CharField(max_length=20, required=False)
    cheque_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    notes = forms.CharField(required=False, max_length=1000, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, lock_supplier=False, **kwargs):
        super().__init__(*args, **kwargs)
        from .services import money_accounts
        self.fields["supplier"].queryset = suppliers()
        self.fields["account"].queryset = money_accounts()
        self.fields["date"].initial = timezone.localdate()
        if lock_supplier:
            self.fields["supplier"].disabled = True

    def clean(self):
        data = super().clean()
        if data.get("mode") == SupplierPayment.Mode.CHEQUE and not data.get("cheque_no"):
            self.add_error("cheque_no", "Enter the cheque number.")
        if data.get("mode") == SupplierPayment.Mode.CASH and data.get("account") and data["account"].kind != Account.Kind.CASH:
            self.add_error("account", "Cash is paid from a cash account.")
        return data


class ApplyAdvanceForm(forms.Form):
    bill = forms.ModelChoiceField(queryset=Bill.objects.none(), label="Bill")
    amount = forms.DecimalField(min_value=Decimal("0.01"), max_digits=14, decimal_places=2)

    def __init__(self, *args, supplier=None, **kwargs):
        super().__init__(*args, **kwargs)
        from .services import open_bills
        self.fields["bill"].queryset = open_bills(supplier) if supplier else Bill.objects.none()
