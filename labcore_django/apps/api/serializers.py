"""API shapes. Serializers only shape data; every write goes through the existing services."""
from django.conf import settings
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.forms_builder.models import TestType
from apps.intake.models import Sample, SampleRequest
from apps.lab.models import TestJob, TestJobAttachment, TestJobStatusLog
from apps.parties.models import Contact, Party


class VersionedMixin(serializers.Serializer):
    """`version` lets the desktop send If-Match on PATCH so two people cannot silently overwrite each other."""
    version = serializers.SerializerMethodField()

    def get_version(self, obj) -> str:
        return obj.updated_at.isoformat() if getattr(obj, "updated_at", None) else ""


class FieldSpecSerializer(serializers.Serializer):
    """One field of a test form (forms_builder TestField.as_spec)."""
    key = serializers.CharField()
    label = serializers.CharField()
    help_text = serializers.CharField(allow_blank=True)
    type = serializers.ChoiceField(choices=["text", "textarea", "number", "select", "multiselect", "date", "checkbox", "file"])
    audience = serializers.ChoiceField(choices=["intake", "result"])
    required = serializers.BooleanField()
    options = serializers.ListField(child=serializers.CharField())
    unit = serializers.CharField(allow_blank=True)
    min = serializers.CharField(allow_null=True)
    max = serializers.CharField(allow_null=True)
    max_file_mb = serializers.IntegerField(allow_null=True, required=False)
    allowed_extensions = serializers.ListField(child=serializers.CharField(), required=False)


class NextActionSerializer(serializers.Serializer):
    status = serializers.CharField()
    label = serializers.CharField()
    note_required = serializers.BooleanField()


class ContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = Contact
        fields = ["id", "name", "mobile", "email", "designation", "department", "whatsapp", "is_primary"]
        read_only_fields = ["id"]


class ClientListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Party
        fields = ["id", "party_code", "party_name", "customer_category", "phone_number", "email", "gst_number", "state_code",
                  "billing_city", "is_active", "updated_at"]


class ClientSerializer(VersionedMixin, serializers.ModelSerializer):
    contacts = ContactSerializer(many=True, read_only=True)
    full_billing_address = serializers.CharField(read_only=True)

    class Meta:
        model = Party
        fields = ["id", "version", "party_code", "party_name", "party_type", "customer_category", "phone_number", "alternate_phone", "email",
                  "contact_person", "company_name", "gst_registered", "gst_number", "pan_number", "state_code",
                  "billing_address_line_1", "billing_address_line_2", "billing_city", "billing_state", "billing_pincode",
                  "credit_limit", "credit_days", "notes", "is_active", "full_billing_address", "contacts", "created_at", "updated_at"]
        read_only_fields = ["id", "party_code", "created_at", "updated_at"]

    def validate(self, attrs):
        gst = attrs.get("gst_number", getattr(self.instance, "gst_number", ""))
        if attrs.get("gst_registered", getattr(self.instance, "gst_registered", False)) and not gst:
            raise serializers.ValidationError({"gst_number": "Enter the GSTIN for a GST-registered client."})
        if gst:
            attrs["gst_number"] = gst.upper()
        return attrs


class TestTypeSerializer(serializers.ModelSerializer):
    sac = serializers.CharField(source="item.hsn_sac", default="", read_only=True)
    industry_rate = serializers.DecimalField(source="item.sale_price", max_digits=14, decimal_places=2, default=None, read_only=True)
    academy_rate = serializers.DecimalField(source="item.academy_price", max_digits=14, decimal_places=2, default=None, read_only=True)
    gst_rate = serializers.DecimalField(source="item.tax_rate", max_digits=5, decimal_places=2, default=None, read_only=True)
    form_fields = serializers.SerializerMethodField()

    class Meta:
        model = TestType
        fields = ["id", "code", "name", "material_category", "description", "turnaround_days", "current_version",
                  "sac", "industry_rate", "academy_rate", "gst_rate", "is_active", "form_fields", "updated_at"]

    @extend_schema_field(FieldSpecSerializer(many=True))
    def get_form_fields(self, obj) -> list:
        version = obj.latest_version()
        return version.fields if version else []


class StatusLogSerializer(serializers.ModelSerializer):
    changed_by = serializers.CharField(source="changed_by.username", default="", read_only=True)

    class Meta:
        model = TestJobStatusLog
        fields = ["old_status", "new_status", "changed_by", "note", "changed_at"]


class AttachmentSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="file.original_name", read_only=True)
    size = serializers.IntegerField(source="file.size", read_only=True)

    class Meta:
        model = TestJobAttachment
        fields = ["id", "file_id", "kind", "name", "size", "visible_to_customer", "created_at"]


class JobListSerializer(serializers.ModelSerializer):
    sample_code = serializers.CharField(source="sample.sample_code", read_only=True)
    material = serializers.CharField(source="sample.material", read_only=True)
    customer_name = serializers.CharField(source="sample.request.customer_name", read_only=True)
    request_no = serializers.CharField(source="sample.request.request_no", read_only=True)
    assigned_to = serializers.CharField(source="assigned_to.username", default="", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    is_overdue = serializers.BooleanField(read_only=True)
    received_at = serializers.DateTimeField(source="sample.received_at", read_only=True, allow_null=True)

    class Meta:
        model = TestJob
        fields = ["id", "job_code", "test_name", "status", "status_label", "priority", "sample_code", "material", "customer_name",
                  "request_no", "assigned_to", "due_date", "is_overdue", "received_at", "started_at", "completed_at", "updated_at"]


class JobDetailSerializer(VersionedMixin, JobListSerializer):
    intake_fields = serializers.SerializerMethodField()
    result_fields = serializers.SerializerMethodField()
    history = StatusLogSerializer(source="status_logs", many=True, read_only=True)
    attachments = AttachmentSerializer(many=True, read_only=True)
    next_actions = serializers.SerializerMethodField()
    report_file_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta(JobListSerializer.Meta):
        fields = JobListSerializer.Meta.fields + ["version", "test_type", "test_type_version", "intake_data", "result_data", "lab_notes",
                                                  "intake_fields", "result_fields", "history", "attachments", "next_actions", "report_file_id"]

    @extend_schema_field(FieldSpecSerializer(many=True))
    def get_intake_fields(self, obj) -> list:
        return obj.specs("intake")

    @extend_schema_field(FieldSpecSerializer(many=True))
    def get_result_fields(self, obj) -> list:
        return obj.specs("result")

    @extend_schema_field(NextActionSerializer(many=True))
    def get_next_actions(self, obj) -> list:
        from apps.lab.services import allowed_next
        user = self.context["request"].user
        return [{"status": s, "label": label, "note_required": note} for s, label, note in allowed_next(obj, user)]


class SampleSerializer(serializers.ModelSerializer):
    request_no = serializers.CharField(source="request.request_no", read_only=True)
    request_id = serializers.UUIDField(read_only=True)
    customer_name = serializers.CharField(source="request.customer_name", read_only=True)
    received_by = serializers.CharField(source="received_by.username", default="", read_only=True)
    jobs = JobListSerializer(many=True, read_only=True)
    qr_payload = serializers.SerializerMethodField()

    class Meta:
        model = Sample
        fields = ["id", "sample_code", "request_id", "request_no", "customer_id", "customer_name", "material", "description", "quantity",
                  "nature", "elements_present", "safety_info", "received_at", "received_by", "condition_on_receipt",
                  "storage_location", "qr_payload", "jobs", "updated_at"]

    def get_qr_payload(self, obj) -> str:
        return f"{settings.ADMIN_BASE_URL.rstrip('/')}/lab/s/{obj.sample_code}/"


class RequestListSerializer(serializers.ModelSerializer):
    sample_count = serializers.IntegerField(read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = SampleRequest
        fields = ["id", "request_no", "customer_id", "customer_name", "contact_name", "mobile", "submitted_at", "status", "status_label",
                  "customer_reference", "sample_count", "applicant_category"]


class RequestDetailSerializer(RequestListSerializer):
    samples = SampleSerializer(many=True, read_only=True)
    payment_status = serializers.SerializerMethodField()

    class Meta(RequestListSerializer.Meta):
        fields = RequestListSerializer.Meta.fields + ["email", "institute", "department", "designation", "billing_address", "notes",
                                                      "payment_reference", "payment_amount", "payment_slip_id", "payment_status", "samples"]

    def get_payment_status(self, obj) -> str:
        from apps.billing.services import payment_status_for_request
        return payment_status_for_request(obj)


# ---------------------------------------------------------------------------- write payloads

class TestRequestSerializer(serializers.Serializer):
    test_type = serializers.UUIDField()
    values = serializers.DictField(required=False, default=dict, help_text="Customer-field values keyed by field key")


class MaterialSerializer(serializers.Serializer):
    material = serializers.CharField(max_length=150)
    description = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
    quantity = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    nature = serializers.CharField(max_length=10, required=False, allow_blank=True, default="")
    elements_present = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    safety_info = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")
    tests = TestRequestSerializer(many=True)

    def validate_tests(self, value):
        if not value:
            raise serializers.ValidationError("Choose at least one test.")
        return value


class RegisterSerializer(serializers.Serializer):
    """Staff registers samples at the counter (same result as the customer filling the form link)."""
    customer = serializers.UUIDField()
    contact = serializers.UUIDField()
    customer_reference = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    notes = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
    applicant_category = serializers.ChoiceField(choices=["academy", "industry"], required=False, allow_blank=True,
                                                 help_text="Blank = use the client's own category")
    receive_now = serializers.BooleanField(default=False, help_text="Mark every sample received immediately")
    materials = MaterialSerializer(many=True)

    def validate_materials(self, value):
        if not value:
            raise serializers.ValidationError("Add at least one sample.")
        return value


class FormLinkSerializer(serializers.Serializer):
    customer = serializers.UUIDField()
    contact = serializers.UUIDField()
    test_types = serializers.ListField(child=serializers.UUIDField(), min_length=1)
    hours = serializers.IntegerField(required=False, min_value=1, max_value=24 * 30)
    send = serializers.BooleanField(default=True)


class ReceiveSerializer(serializers.Serializer):
    condition = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    location = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")


class StatusChangeSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=TestJob.Status.choices)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    report = serializers.FileField(required=False, help_text="Signed report PDF, needed for report_uploaded")


class AssignSerializer(serializers.Serializer):
    assigned_to = serializers.IntegerField(allow_null=True)
    priority = serializers.ChoiceField(choices=TestJob.Priority.choices, required=False)


class AttachmentUploadSerializer(serializers.Serializer):
    file = serializers.FileField()
    visible_to_customer = serializers.BooleanField(default=False)


# ---------------------------------------------------------------------------- response shapes (documentation only)
# These describe JSON the views already build by hand, so the generated desktop client gets typed classes.

class ChoiceSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()


class CompanyInfoSerializer(serializers.Serializer):
    name = serializers.CharField()
    short_name = serializers.CharField()
    state_code = serializers.CharField()
    gstin = serializers.CharField()
    sample_prefix = serializers.CharField()


class MeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()
    name = serializers.CharField()
    email = serializers.CharField()
    role = serializers.CharField(allow_null=True)
    modules = serializers.DictField(child=serializers.ListField(child=serializers.CharField()),
                                   help_text="{module: [actions the user may do]}, e.g. {\"tests\": [\"view\", \"edit\"]}")
    company = CompanyInfoSerializer()
    server_time = serializers.DateTimeField()


class StateSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()


class StaffSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()
    name = serializers.CharField()


class LabelTemplateSerializer(serializers.Serializer):
    """The default sample-label template (Settings → Templates), so desktop labels match the web."""
    name = serializers.CharField()
    label_size = serializers.CharField(help_text="50x25, 38x25, 100x50 or a4")
    width_mm = serializers.IntegerField()
    height_mm = serializers.IntegerField()
    show_customer = serializers.BooleanField()
    show_material = serializers.BooleanField()
    show_tests = serializers.BooleanField()
    show_date = serializers.BooleanField()


class LookupsSerializer(serializers.Serializer):
    label_template = LabelTemplateSerializer()
    states = StateSerializer(many=True)
    gst_rates = serializers.ListField(child=serializers.CharField())
    test_statuses = ChoiceSerializer(many=True)
    priorities = ChoiceSerializer(many=True)
    customer_categories = ChoiceSerializer(many=True)
    units = ChoiceSerializer(many=True)
    staff = StaffSerializer(many=True)


class SyncContactSerializer(ContactSerializer):
    customer = serializers.UUIDField()

    class Meta(ContactSerializer.Meta):
        fields = list(ContactSerializer.Meta.fields) + ["customer"]


class SyncSerializer(serializers.Serializer):
    server_time = serializers.DateTimeField()
    clients = ClientListSerializer(many=True, required=False)
    contacts = SyncContactSerializer(many=True, required=False)
    test_types = TestTypeSerializer(many=True, required=False)


class ScanResultSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["sample", "test", "request"])
    id = serializers.UUIDField()
    code = serializers.CharField()
    sample_id = serializers.UUIDField(required=False)


class DashboardCountsSerializer(serializers.Serializer):
    pending = serializers.IntegerField()
    awaiting_sample = serializers.IntegerField()
    in_testing = serializers.IntegerField()
    on_hold = serializers.IntegerField()
    completed = serializers.IntegerField()
    report_uploaded = serializers.IntegerField()
    overdue = serializers.IntegerField()
    due_today = serializers.IntegerField()
    materials_in_lab = serializers.IntegerField()
    submitted_today = serializers.IntegerField()


class WorkloadSerializer(serializers.Serializer):
    username = serializers.CharField()
    open = serializers.IntegerField()
    overdue = serializers.IntegerField()


class LabDashboardSerializer(serializers.Serializer):
    counts = DashboardCountsSerializer()
    workload = WorkloadSerializer(many=True)
    overdue = JobListSerializer(many=True)


class LiveTestSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    job_code = serializers.CharField()
    test_name = serializers.CharField()
    status = serializers.CharField()
    status_label = serializers.CharField()


class LiveSampleSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    sample_code = serializers.CharField()
    customer_name = serializers.CharField()
    material = serializers.CharField()
    stage_index = serializers.IntegerField(help_text="0 Submitted, 1 Received, 2 Testing, 3 Report due, 4 Report ready")
    stage = serializers.CharField()
    last_activity = serializers.DateTimeField(allow_null=True)
    tests = LiveTestSerializer(many=True)


class LiveEventSerializer(serializers.Serializer):
    at = serializers.DateTimeField()
    sample_code = serializers.CharField()
    job_id = serializers.UUIDField(allow_null=True)
    status = serializers.CharField()
    text = serializers.CharField()
    by = serializers.CharField()
    note = serializers.CharField()


class LiveFeedSerializer(serializers.Serializer):
    stages = serializers.ListField(child=serializers.CharField())
    samples = LiveSampleSerializer(many=True)
    events = LiveEventSerializer(many=True)


class FileLinkResultSerializer(serializers.Serializer):
    url = serializers.CharField()
    name = serializers.CharField()
    content_type = serializers.CharField()
    size = serializers.IntegerField()


class FormLinkResultSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    url = serializers.CharField()
    expires_at = serializers.DateTimeField()
    sent = serializers.BooleanField()
