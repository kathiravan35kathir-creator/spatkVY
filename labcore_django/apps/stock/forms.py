from django import forms
from django.utils import timezone

from .models import Batch, Godown


def _items():
    from .services import tracked_items
    return tracked_items().order_by("name")


class AdjustForm(forms.Form):
    DIRECTIONS = [("add", "Add stock (found, received without bill)"), ("remove", "Remove stock (damaged, used, expired, lost)")]
    item = forms.ModelChoiceField(queryset=None)
    direction = forms.ChoiceField(choices=DIRECTIONS, initial="remove")
    qty = forms.DecimalField(label="Quantity", min_value=0.001, max_digits=14, decimal_places=3)
    godown = forms.ModelChoiceField(queryset=None, required=False, empty_label="Default godown")
    batch = forms.ModelChoiceField(queryset=Batch.objects.none(), required=False, empty_label="— no batch —")
    date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    reason = forms.CharField(max_length=200, help_text="e.g. Used for calibration, broken bottle, physical count")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["item"].queryset = _items()
        self.fields["godown"].queryset = Godown.objects.filter(is_deleted=False)
        self.fields["batch"].queryset = Batch.objects.filter(is_deleted=False).select_related("item")
        self.fields["batch"].label_from_instance = lambda b: f"{b.item.name} · {b}"
        self.fields["date"].initial = timezone.localdate()


class TransferForm(forms.Form):
    item = forms.ModelChoiceField(queryset=None)
    qty = forms.DecimalField(label="Quantity", min_value=0.001, max_digits=14, decimal_places=3)
    from_godown = forms.ModelChoiceField(queryset=None, label="From")
    to_godown = forms.ModelChoiceField(queryset=None, label="To")
    note = forms.CharField(max_length=200, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["item"].queryset = _items()
        self.fields["from_godown"].queryset = self.fields["to_godown"].queryset = Godown.objects.filter(is_deleted=False)


class GodownForm(forms.ModelForm):
    class Meta:
        model = Godown
        fields = ["name", "address"]


class BatchForm(forms.ModelForm):
    class Meta:
        model = Batch
        fields = ["number", "mfg_date", "expiry_date", "mrp"]
        widgets = {"mfg_date": forms.DateInput(attrs={"type": "date"}), "expiry_date": forms.DateInput(attrs={"type": "date"})}


class SerialsForm(forms.Form):
    item = forms.ModelChoiceField(queryset=None)
    serials = forms.CharField(widget=forms.Textarea(attrs={"rows": 4}), help_text="One per line, or scan them one after another.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["item"].queryset = _items().filter(track_serials=True)
