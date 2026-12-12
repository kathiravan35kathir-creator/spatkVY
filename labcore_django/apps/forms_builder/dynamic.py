"""Build real, validated Django forms from a published field snapshot."""
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from apps.files.services import validate_upload


class SnapshotFileField(forms.FileField):
    def __init__(self, *, allowed_extensions, max_file_mb, **kwargs):
        self.allowed_extensions, self.max_file_mb = allowed_extensions, max_file_mb
        super().__init__(**kwargs)
        self.widget.attrs["accept"] = ",".join("." + e for e in allowed_extensions)

    def clean(self, data, initial=None):
        upload = super().clean(data, initial)
        if upload:
            try:
                validate_upload(upload, self.allowed_extensions, self.max_file_mb)
            except ValidationError as error:
                raise forms.ValidationError(error.messages)
        return upload


def build_field(spec: dict) -> forms.Field:
    label = f"{spec['label']} ({spec['unit']})" if spec.get("unit") else spec["label"]
    common = {"label": label, "required": spec.get("required", False), "help_text": spec.get("help_text", "")}
    kind = spec["type"]
    if kind == "textarea":
        return forms.CharField(max_length=4000, widget=forms.Textarea(attrs={"rows": 3}), **common)
    if kind == "number":
        field = forms.DecimalField(max_digits=18, decimal_places=6,
                                   min_value=Decimal(spec["min"]) if spec.get("min") is not None else None,
                                   max_value=Decimal(spec["max"]) if spec.get("max") is not None else None, **common)
        field.widget.attrs.update({"inputmode": "decimal", "step": "any"})
        return field
    if kind == "select":
        return forms.ChoiceField(choices=[("", "Select…")] + [(o, o) for o in spec.get("options", [])], **common)
    if kind == "multiselect":
        return forms.MultipleChoiceField(choices=[(o, o) for o in spec.get("options", [])], widget=forms.CheckboxSelectMultiple, **common)
    if kind == "date":
        return forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), **common)
    if kind == "checkbox":
        return forms.BooleanField(**common)
    if kind == "file":
        return SnapshotFileField(allowed_extensions=spec.get("allowed_extensions") or ["pdf", "jpg", "jpeg", "png"],
                                 max_file_mb=spec.get("max_file_mb") or 10, **common)
    return forms.CharField(max_length=500, **common)


def form_class_for(field_specs: list[dict]) -> type[forms.Form]:
    attrs = {spec["key"]: build_field(spec) for spec in field_specs}
    return type("SnapshotForm", (forms.Form,), attrs)


def file_keys(field_specs):
    return [s["key"] for s in field_specs if s["type"] == "file"]


def to_json(field_specs, cleaned: dict) -> dict:
    """Plain JSON values; file fields are filled in separately with stored file ids."""
    data = {}
    for spec in field_specs:
        key = spec["key"]
        if spec["type"] == "file":
            continue
        value = cleaned.get(key)
        if isinstance(value, Decimal):
            value = format(value.normalize(), "f")
        elif hasattr(value, "isoformat"):
            value = value.isoformat()
        data[key] = value
    return data


def display_rows(field_specs, data: dict):
    """(label, value, unit, type) tuples for showing stored data with the labels it was entered under."""
    rows = []
    for spec in field_specs:
        value = data.get(spec["key"])
        if isinstance(value, list):
            value = ", ".join(value)
        elif isinstance(value, bool):
            value = "Yes" if value else "No"
        rows.append((spec["label"], value, spec.get("unit", ""), spec["type"]))
    return rows
