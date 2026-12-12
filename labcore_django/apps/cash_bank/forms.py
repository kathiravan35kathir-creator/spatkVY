from django import forms
from django.utils import timezone

from apps.ledger.models import Account


class AccountForm(forms.Form):
    kind = forms.ChoiceField(choices=[(Account.Kind.BANK, "Bank account"), (Account.Kind.CASH, "Cash (petty cash, counter…)")])
    name = forms.CharField(max_length=120, help_text="e.g. HDFC current account, Petty cash")
    bank_name = forms.CharField(max_length=120, required=False)
    account_number = forms.CharField(max_length=30, required=False)
    ifsc = forms.CharField(label="IFSC", max_length=11, required=False)


class TransferForm(forms.Form):
    date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    from_account = forms.ModelChoiceField(queryset=Account.objects.none(), label="From")
    to_account = forms.ModelChoiceField(queryset=Account.objects.none(), label="To")
    amount = forms.DecimalField(label="Amount (₹)", min_value=0.01, max_digits=14, decimal_places=2)
    reference = forms.CharField(label="Reference / cheque no.", max_length=60, required=False)
    notes = forms.CharField(max_length=300, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .services import money_accounts
        self.fields["from_account"].queryset = self.fields["to_account"].queryset = money_accounts()
        self.fields["date"].initial = timezone.localdate()

    def clean(self):
        data = super().clean()
        if data.get("from_account") and data.get("from_account") == data.get("to_account"):
            self.add_error("to_account", "Choose a different account.")
        return data


class CancelForm(forms.Form):
    reason = forms.CharField(max_length=200)
