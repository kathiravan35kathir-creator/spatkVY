from django import forms

from .models import TestJob


class StatusChangeForm(forms.Form):
    new_status = forms.ChoiceField(choices=TestJob.Status.choices)
    note = forms.CharField(max_length=500, required=False, widget=forms.TextInput(attrs={"placeholder": "Note (required for re-test or cancel)"}))
    report = forms.FileField(required=False, widget=forms.ClearableFileInput(attrs={"accept": ".pdf"}))


class AttachmentForm(forms.Form):
    file = forms.FileField()
    kind = forms.ChoiceField(choices=[("raw_data", "Raw data / result file"), ("photo", "Photo")])


class BoardFilterForm(forms.Form):
    q = forms.CharField(required=False, label="Search")
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), ("open", "All open")] + list(TestJob.Status.choices))
    test_type = forms.UUIDField(required=False)
    customer = forms.UUIDField(required=False)
    date_from = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    overdue = forms.BooleanField(required=False)
