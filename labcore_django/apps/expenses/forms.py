from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.gst.gstin import validate_gstin
from apps.ledger.models import Account
from apps.parties.models import Party

from .models import Category, Expense

GST_CHOICES = [(r, f"{r}%") for r in ("0", "5", "12", "18", "28")]


class ExpenseForm(forms.Form):
    date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    category = forms.ModelChoiceField(queryset=Category.objects.none(), empty_label="Choose a category…")
    amount = forms.DecimalField(label="Amount (₹)", min_value=Decimal("0.01"), max_digits=14, decimal_places=2)
    party = forms.ModelChoiceField(queryset=Party.objects.none(), required=False, empty_label="— none —", label="Party (optional)")
    payee_name = forms.CharField(label="Paid to", max_length=180, required=False)
    description = forms.CharField(max_length=300, required=False)
    mode = forms.ChoiceField(choices=Expense.Mode.choices, label="Paid by")
    account = forms.ModelChoiceField(queryset=Account.objects.none(), label="From account")
    reference = forms.CharField(label="UPI / UTR / cheque no.", max_length=60, required=False)
    bill_no = forms.CharField(label="Bill / receipt no.", max_length=40, required=False)
    gst_rate = forms.TypedChoiceField(label="GST", coerce=Decimal, choices=GST_CHOICES, initial="0")
    amount_includes_tax = forms.BooleanField(label="Amount includes GST", required=False, initial=True)
    supplier_gstin = forms.CharField(label="Supplier GSTIN", max_length=15, required=False, validators=[validate_gstin])
    itc_eligible = forms.BooleanField(label="Claim input tax credit", required=False, initial=True)
    notes = forms.CharField(required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2}))

    TAX_FIELDS = ("gst_rate", "amount_includes_tax", "supplier_gstin", "itc_eligible", "bill_no")

    def __init__(self, *args, kind=Category.Kind.EXPENSE, **kwargs):
        super().__init__(*args, **kwargs)
        from .services import money_accounts
        self.kind = kind
        self.fields["category"].queryset = Category.objects.filter(kind=kind, is_active=True, is_deleted=False)
        self.fields["party"].queryset = Party.objects.filter(is_deleted=False, is_active=True).order_by("party_name")
        self.fields["account"].queryset = money_accounts()
        self.fields["date"].initial = timezone.localdate()
        if kind == Category.Kind.INCOME:
            for name in self.TAX_FIELDS:
                del self.fields[name]
            self.fields["payee_name"].label = "Received from"
            self.fields["mode"].label = "Received by"
            self.fields["account"].label = "Into account"

    def clean(self):
        data = super().clean()
        if data.get("mode") == Expense.Mode.CASH and data.get("account") and data["account"].kind != Account.Kind.CASH:
            self.add_error("account", "Cash goes through a cash account.")
        if self.kind == Category.Kind.EXPENSE and data.get("gst_rate") and not data.get("supplier_gstin") and not (
                data.get("party") and data["party"].gst_registered):
            self.add_error("supplier_gstin", "Enter the supplier's GSTIN to claim GST, or set GST to 0%.")
        return data


class CategoryForm(forms.Form):
    kind = forms.ChoiceField(choices=Category.Kind.choices)
    name = forms.CharField(max_length=80)
    default_gst_rate = forms.TypedChoiceField(label="Usual GST", coerce=Decimal, choices=GST_CHOICES, initial="0")


class CancelForm(forms.Form):
    reason = forms.CharField(max_length=200)
