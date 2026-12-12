import json

from django import forms

from .models import TestField, TestType


class TestTypeForm(forms.ModelForm):
    class Meta:
        model = TestType
        fields = ["code", "name", "material_category", "description", "item", "turnaround_days", "sort_order", "is_active"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.items.models import Item
        self.fields["item"].queryset = Item.objects.filter(is_deleted=False, is_active=True).exclude(item_type=Item.ItemType.PRODUCT)
        self.fields["item"].required = False

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()


class TestFieldForm(forms.ModelForm):
    options_text = forms.CharField(label="Choices", required=False, widget=forms.Textarea(attrs={"rows": 3}),
                                   help_text="One choice per line (for 'Choose one' / 'Choose many')")

    class Meta:
        model = TestField
        fields = ["label", "key", "field_type", "audience", "required", "help_text", "unit", "min_value", "max_value", "max_file_mb", "allowed_extensions", "sort_order"]

    def __init__(self, *args, test_type=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.test_type = test_type or self.instance.test_type
        self.fields["key"].required = False
        self.fields["key"].help_text = "Internal name; filled from the label if left blank. Cannot change after publishing."
        if self.instance.pk:
            self.fields["options_text"].initial = "\n".join(self.instance.options or [])
            if self.test_type.is_published:
                self.fields["key"].disabled = True

    def clean_key(self):
        from django.utils.text import slugify
        key = self.cleaned_data.get("key") or slugify(self.cleaned_data.get("label") or self.data.get("label", "")).replace("-", "_")
        key = key[:50]
        if key and not key[0].isalpha():
            key = "f_" + key[:48]
        clash = TestField.objects.filter(test_type=self.test_type, key=key, is_deleted=False).exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError("Another field already uses this key.")
        return key

    def clean(self):
        cleaned = super().clean()
        options = [line.strip() for line in (cleaned.get("options_text") or "").splitlines() if line.strip()]
        self.instance.options = options
        if cleaned.get("field_type") in (TestField.FieldType.SELECT, TestField.FieldType.MULTISELECT) and not options:
            self.add_error("options_text", "Add at least one choice, one per line.")
        return cleaned
