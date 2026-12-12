"""Form builder: test types and their fields, editable without code changes.

Edits are drafts until published. Publishing snapshots the fields into TestTypeVersion, and every
submission records the version it used, so later edits never change the meaning of old data.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models, transaction
from django.utils import timezone

from apps.core.models import BusinessModel

key_validator = RegexValidator(r"^[a-z][a-z0-9_]{0,49}$", "Use lowercase letters, digits and underscores, starting with a letter.")


class TestType(BusinessModel):
    code = models.CharField(max_length=20, unique=True, help_text="Short code, e.g. CV")
    name = models.CharField(max_length=150)
    material_category = models.CharField("Study group", max_length=80, blank=True, help_text="e.g. Electrochemical studies, Optical studies")
    description = models.TextField(blank=True, help_text="Shown to the customer at the top of the form")
    item = models.ForeignKey("items.Item", null=True, blank=True, on_delete=models.SET_NULL, related_name="test_types",
                             help_text="Billable item (rate, GST %, SAC) used when invoicing this test")
    turnaround_days = models.PositiveSmallIntegerField(default=7, help_text="Days from sample receipt to due date")
    sort_order = models.PositiveIntegerField(default=0)
    current_version = models.PositiveIntegerField(default=0)
    has_unpublished_changes = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "name"]
        permissions = [("publish_testtype", "Can publish test type forms")]

    def __str__(self):
        return f"{self.code} – {self.name}"

    @property
    def is_published(self):
        return self.current_version > 0

    def latest_version(self):
        return self.versions.filter(version=self.current_version).first()

    @transaction.atomic
    def publish(self, user) -> "TestTypeVersion":
        locked = TestType.objects.select_for_update().get(pk=self.pk)
        fields = [f.as_spec() for f in locked.fields.filter(is_deleted=False).order_by("sort_order", "created_at")]
        if not any(f["audience"] == TestField.Audience.INTAKE for f in fields):
            raise ValidationError("Add at least one customer field before publishing.")
        locked.current_version += 1
        locked.has_unpublished_changes = False
        locked.save(update_fields=["current_version", "has_unpublished_changes", "updated_at"])
        version = TestTypeVersion.objects.create(test_type=locked, version=locked.current_version, fields=fields,
                                                 name=locked.name, published_by=user if user and user.is_authenticated else None)
        self.current_version, self.has_unpublished_changes = locked.current_version, False
        return version


class TestField(BusinessModel):
    class FieldType(models.TextChoices):
        TEXT = "text", "Short text"
        TEXTAREA = "textarea", "Long text"
        NUMBER = "number", "Number"
        SELECT = "select", "Choose one"
        MULTISELECT = "multiselect", "Choose many"
        DATE = "date", "Date"
        CHECKBOX = "checkbox", "Yes / No"
        FILE = "file", "File upload"

    class Audience(models.TextChoices):
        INTAKE = "intake", "Customer fills (sample form)"
        RESULT = "result", "Lab fills (test result)"

    test_type = models.ForeignKey(TestType, on_delete=models.CASCADE, related_name="fields")
    key = models.CharField(max_length=50, validators=[key_validator])
    label = models.CharField(max_length=150)
    help_text = models.CharField(max_length=255, blank=True)
    field_type = models.CharField(max_length=12, choices=FieldType.choices, default=FieldType.TEXT)
    audience = models.CharField(max_length=8, choices=Audience.choices, default=Audience.INTAKE)
    required = models.BooleanField(default=False)
    options = models.JSONField(default=list, blank=True, help_text="Choices for select fields")
    unit = models.CharField(max_length=20, blank=True, help_text="e.g. mm, kN, MPa")
    min_value = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    max_value = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    max_file_mb = models.PositiveSmallIntegerField(default=10)
    allowed_extensions = models.CharField(max_length=100, blank=True, default="pdf,jpg,jpeg,png", help_text="Comma separated, for file fields")
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "created_at"]
        constraints = [models.UniqueConstraint(fields=["test_type", "key"], condition=models.Q(is_deleted=False), name="uniq_live_field_key")]

    def __str__(self):
        return self.label

    def clean(self):
        if self.field_type in (self.FieldType.SELECT, self.FieldType.MULTISELECT) and not self.options:
            raise ValidationError("Add at least one choice for this field.")
        if self.min_value is not None and self.max_value is not None and self.min_value > self.max_value:
            raise ValidationError("Maximum must be greater than minimum.")

    def as_spec(self) -> dict:
        return {
            "key": self.key, "label": self.label, "help_text": self.help_text, "type": self.field_type,
            "audience": self.audience, "required": self.required, "options": list(self.options or []), "unit": self.unit,
            "min": str(self.min_value) if self.min_value is not None else None,
            "max": str(self.max_value) if self.max_value is not None else None,
            "max_file_mb": self.max_file_mb,
            "allowed_extensions": [e.strip().lower().lstrip(".") for e in self.allowed_extensions.split(",") if e.strip()],
        }


class TestTypeVersion(models.Model):
    """Immutable snapshot of a test type's fields at publish time."""
    test_type = models.ForeignKey(TestType, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    name = models.CharField(max_length=150)
    fields = models.JSONField()
    published_at = models.DateTimeField(default=timezone.now)
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-version"]
        constraints = [models.UniqueConstraint(fields=["test_type", "version"], name="uniq_testtype_version")]

    def __str__(self):
        return f"{self.test_type.code} v{self.version}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise RuntimeError("Published versions cannot be changed")
        return super().save(*args, **kwargs)

    def fields_for(self, audience):
        return [f for f in self.fields if f["audience"] == audience]
