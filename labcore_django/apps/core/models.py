"""Shared base models and company-wide tables."""
import uuid

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models, transaction

from apps.gst.gstin import validate_gstin
from apps.gst.states import CHOICES as STATE_CHOICES, HOME_STATE


class BusinessModel(models.Model):
    """Base for every business record: UUID key, who/when columns, soft delete."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="%(app_label)s_%(class)s_created")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="%(app_label)s_%(class)s_updated")
    is_active = models.BooleanField(default=True)
    is_deleted = models.BooleanField(default=False)

    class Meta:
        abstract = True


class CustomerOwnedModel(BusinessModel):
    """A row that belongs to exactly one customer.

    `customer_id` is the column PostgreSQL Row Level Security filters on for the portal role
    (see apps/portal/migrations). Portal code must take the customer only from the session.
    """
    customer = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+", db_index=True)

    class Meta:
        abstract = True


class NumberSeries(models.Model):
    """Gap-free document numbers, one counter per (key, period). Row-locked while in use."""
    key = models.CharField(max_length=40)
    period = models.CharField(max_length=16, help_text="e.g. 2612 for Dec 2026, or 2026-27 for a financial year")
    next_number = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["key", "period"], name="uniq_numberseries_key_period")]
        verbose_name_plural = "Number series"

    def __str__(self):
        return f"{self.key} {self.period} → {self.next_number}"

    @classmethod
    def take(cls, key: str, period: str) -> int:
        """Return the next number for (key, period) and advance the counter atomically."""
        with transaction.atomic():
            cls.objects.get_or_create(key=key, period=period)
            series = cls.objects.select_for_update().get(key=key, period=period)
            number = series.next_number
            series.next_number = number + 1
            series.save(update_fields=["next_number"])
            return number


DEFAULT_TERMS = "\n".join([
    "1. Payment is due by the due date shown.",
    "2. Results relate only to the samples received.",
    "3. Please quote the invoice number with your payment.",
])


class CompanyProfile(models.Model):
    """Single row holding company details and lab preferences (Settings → Company)."""
    legal_name = models.CharField(max_length=180, default="SparkVy Advanced Research & Innovations")
    short_name = models.CharField(max_length=60, default="Sparkvy")
    gstin = models.CharField("GSTIN", max_length=15, blank=True, validators=[validate_gstin])
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    website = models.URLField(blank=True)
    sample_prefix = models.CharField(max_length=6, default="SVY", help_text="Sample IDs look like SVY-2612-0001")
    form_link_hours = models.PositiveIntegerField(default=72, help_text="How long a customer form link stays valid")
    courier_address = models.TextField(blank=True, help_text="Shown to customers after they submit, for sending samples")
    # ---- Billing (SparkVy Billing, PLAN.md §12)
    class GstType(models.TextChoices):
        REGULAR = "regular", "Regular (charges GST)"
        COMPOSITION = "composition", "Composition (bill of supply)"
        UNREGISTERED = "unregistered", "Not registered (bill of supply)"

    class Theme(models.TextChoices):
        CLASSIC = "classic", "A4 classic"
        MODERN = "modern", "A4 modern"
        COMPACT = "compact", "A5 compact"

    gst_type = models.CharField("GST registration", max_length=12, choices=GstType.choices, default=GstType.REGULAR)
    state_code = models.CharField("State", max_length=2, choices=STATE_CHOICES, default=HOME_STATE,
                                  help_text="Decides CGST + SGST (same state) or IGST (other state)")
    pan = models.CharField("PAN", max_length=10, blank=True)
    bank_name = models.CharField(max_length=120, blank=True)
    bank_account_name = models.CharField("Account name", max_length=120, blank=True)
    bank_account_no = models.CharField("Account number", max_length=30, blank=True)
    bank_ifsc = models.CharField("IFSC", max_length=11, blank=True)
    bank_branch = models.CharField("Branch", max_length=120, blank=True)
    upi_id = models.CharField("UPI ID", max_length=60, blank=True, help_text="Printed as a QR code on invoices, e.g. sparkvy@okaxis")
    logo = models.ForeignKey("files.StoredFile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    signature = models.ForeignKey("files.StoredFile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    invoice_prefix = models.CharField(max_length=6, default="SVY", help_text="Invoices look like SVY/26-27/0001")
    invoice_theme = models.CharField(max_length=10, choices=Theme.choices, default=Theme.CLASSIC)
    invoice_due_days = models.PositiveSmallIntegerField(default=15, help_text="Default payment terms in days")
    quotation_valid_days = models.PositiveSmallIntegerField(default=30)
    default_terms = models.TextField(blank=True, default=DEFAULT_TERMS)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def charges_gst(self):
        return self.gst_type == self.GstType.REGULAR

    class Meta:
        verbose_name = "Company profile"

    def __str__(self):
        return self.legal_name

    @classmethod
    def get(cls) -> "CompanyProfile":
        profile = cls.objects.order_by("pk").first()
        return profile or cls.objects.create()


class AuditLog(models.Model):
    """Append-only record of logins and data changes. Never updated or deleted by the app."""
    class Action(models.TextChoices):
        LOGIN_OK = "login_ok", "Login"
        LOGIN_FAIL = "login_fail", "Login failed"
        LOGOUT = "logout", "Logout"
        OTP_OK = "otp_ok", "OTP verified"
        OTP_FAIL = "otp_fail", "OTP failed"
        CREATE = "create", "Created"
        UPDATE = "update", "Updated"
        DELETE = "delete", "Deleted"
        STATUS = "status_change", "Status changed"
        EXPORT = "export", "Exported"
        FILE_DOWNLOAD = "file_download", "File downloaded"
        FORM_SUBMIT = "form_submit", "Form submitted"
        ACCESS_DENIED = "access_denied", "Access denied"

    at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor_type = models.CharField(max_length=10, default="staff")  # staff | customer | public | system
    actor_id = models.CharField(max_length=64, blank=True)
    actor_label = models.CharField(max_length=150, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    action = models.CharField(max_length=20, choices=Action.choices, db_index=True)
    object_type = models.CharField(max_length=80, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    object_label = models.CharField(max_length=200, blank=True)
    changes = models.JSONField(default=dict, blank=True, encoder=DjangoJSONEncoder)

    class Meta:
        ordering = ["-at"]
        indexes = [models.Index(fields=["object_type", "object_id"])]

    def __str__(self):
        return f"{self.at:%Y-%m-%d %H:%M} {self.actor_label} {self.action} {self.object_type}"

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise RuntimeError("AuditLog rows are append-only")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AuditLog rows are append-only")


class DocumentTemplate(models.Model):
    """A chosen design plus guided options for one kind of printed document or message (Settings → Templates).
    One template per kind is the default; printing can also pick another one."""
    kind = models.CharField(max_length=24, db_index=True)
    name = models.CharField(max_length=80)
    design = models.CharField(max_length=24)
    options = models.JSONField(default=dict, blank=True, help_text="Only values that differ from the design's defaults")
    is_default = models.BooleanField(default=False)
    builtin = models.BooleanField(default=False, help_text="Comes with SparkVy: can be changed and reset, not deleted")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["kind", "-is_default", "-builtin", "name"]
        constraints = [
            models.UniqueConstraint(fields=["kind"], condition=models.Q(is_default=True), name="core_one_default_template_per_kind"),
            models.UniqueConstraint(fields=["kind", "name"], name="core_template_name_unique_per_kind"),
        ]

    def __str__(self):
        return f"{self.kind_label}: {self.name}"

    @property
    def kind_label(self):
        from .doc_templates import KINDS
        return KINDS[self.kind].label if self.kind in KINDS else self.kind

    @property
    def family(self):
        from .doc_templates import KINDS
        return KINDS[self.kind].family

    @property
    def design_label(self):
        from .doc_templates import designs_for
        return designs_for(self.kind).get(self.design, (self.design,))[0]

    def values(self) -> dict:
        from .doc_templates import effective
        return effective(self.kind, self.design, self.options)

    @classmethod
    def for_kind(cls, kind: str, pk=None) -> "DocumentTemplate":
        """The template to use: the one asked for (if it is of this kind), else the default, else the first design."""
        from .doc_templates import default_design
        query = cls.objects.filter(kind=kind)
        chosen = query.filter(pk=pk).first() if pk else None
        return chosen or query.filter(is_default=True).first() or query.first() or cls(kind=kind, name="Standard", design=default_design(kind))


def ensure_builtin_templates(**_kwargs):
    """Adds any missing built-in template and a default per kind. Only ever adds rows; never changes saved ones."""
    from django.db import connection
    from .doc_templates import KINDS, builtin_rows
    if DocumentTemplate._meta.db_table not in connection.introspection.table_names():
        return
    theme = CompanyProfile.objects.values_list("invoice_theme", flat=True).first() or "classic"
    for kind, design, name in builtin_rows():
        DocumentTemplate.objects.get_or_create(kind=kind, design=design, builtin=True, defaults={"name": name})
    for kind in KINDS:
        rows = DocumentTemplate.objects.filter(kind=kind)
        if not rows.filter(is_default=True).exists():
            first = rows.filter(builtin=True, design=theme).first() if KINDS[kind].family == "billing" else None
            first = first or rows.filter(builtin=True).order_by("pk").first()
            if first:
                rows.filter(pk=first.pk).update(is_default=True)
