"""Desktop API (PLAN v2 §5). Thin: permissions + shaping here, every rule in the existing services."""
from datetime import datetime

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import exceptions, generics, status
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.modules import grid_for
from apps.accounts.roles import role_of
from apps.core import audit
from apps.core.models import AuditLog, CompanyProfile
from apps.files.models import StoredFile
from apps.files.services import save_upload, signed_url
from apps.forms_builder import dynamic
from apps.forms_builder.models import TestType
from apps.gst.states import CHOICES as STATE_CHOICES
from apps.intake import services as intake
from apps.intake.models import Sample, SampleRequest
from apps.items.models import Item
from apps.lab import queries
from apps.lab import services as lab
from apps.lab.models import TestJob, TestJobAttachment
from apps.parties.models import Contact, Party

from . import serializers as s
from .exceptions import Conflict

User = get_user_model()


def needs(*perms):
    """Permission class: the user must hold every Django permission listed (same checks as the web)."""
    class _Needs(BasePermission):
        message = "Your role does not allow this."

        def has_permission(self, request, view):
            return bool(request.user and request.user.is_authenticated and request.user.has_perms(perms))
    _Needs.__name__ = "Needs_" + "_".join(p.replace(".", "_") for p in perms)
    return _Needs


def by_method(**rules):
    """{"GET": (perms...), "POST": (perms...)} -> permission class."""
    class _ByMethod(BasePermission):
        message = "Your role does not allow this."

        def has_permission(self, request, view):
            perms = rules.get(request.method, rules.get("default", ()))
            return bool(request.user and request.user.is_authenticated and request.user.has_perms(perms))
    return _ByMethod


def check_version(request, obj):
    """If-Match: <version from the last GET>. A mismatch means someone else saved in between."""
    expected = request.headers.get("If-Match", "").strip('"')
    if expected and obj.updated_at.isoformat() != expected:
        raise Conflict()


def _django_errors(error: DjangoValidationError):
    return exceptions.ValidationError(error.message_dict if hasattr(error, "error_dict") else {"detail": error.messages})


# ---------------------------------------------------------------------------- session info and lookups

class MeView(APIView):
    @extend_schema(tags=["session"], responses={200: s.MeSerializer})
    def get(self, request):
        user = request.user
        company = CompanyProfile.get()
        return Response({
            "id": user.pk, "username": user.username, "name": user.get_full_name() or user.username, "email": user.email,
            "role": role_of(user), "modules": grid_for(user),
            "company": {"name": company.legal_name, "short_name": company.short_name, "state_code": company.state_code,
                        "gstin": company.gstin, "sample_prefix": company.sample_prefix},
            "server_time": timezone.now().isoformat(),
        })


class LookupsView(APIView):
    @extend_schema(tags=["session"], responses={200: s.LookupsSerializer})
    def get(self, request):
        from apps.core.models import DocumentTemplate
        label = DocumentTemplate.for_kind("label")
        values = label.values()
        return Response({
            "label_template": {"name": label.name, **{k: values[k] for k in (
                "label_size", "width_mm", "height_mm", "show_customer", "show_material", "show_tests", "show_date")}},
            "states": [{"code": c, "name": n} for c, n in STATE_CHOICES if c],
            "gst_rates": ["0", "5", "12", "18", "28"],
            "test_statuses": [{"value": v, "label": l} for v, l in TestJob.Status.choices],
            "priorities": [{"value": v, "label": l} for v, l in TestJob.Priority.choices],
            "customer_categories": [{"value": v, "label": l} for v, l in Party.CustomerCategory.choices],
            "units": [{"value": v, "label": l} for v, l in Item.Unit.choices],
            "staff": [{"id": u.pk, "username": u.username, "name": u.get_full_name() or u.username}
                      for u in User.objects.filter(is_active=True).order_by("username")],
        })


class SyncView(APIView):
    """Master data changed since a time, for the desktop's local SQLite search cache."""
    @extend_schema(tags=["session"], parameters=[OpenApiParameter("since", OpenApiTypes.DATETIME, required=False)],
                   responses={200: s.SyncSerializer})
    def get(self, request):
        since = parse_datetime(request.query_params.get("since", "") or "") or datetime(2000, 1, 1, tzinfo=timezone.get_current_timezone())
        now = timezone.now()
        data = {"server_time": now.isoformat()}
        user = request.user
        if user.has_perm("parties.view_party"):
            data["clients"] = s.ClientListSerializer(Party.objects.filter(updated_at__gt=since, is_deleted=False), many=True).data
            data["contacts"] = s.ContactSerializer(Contact.objects.filter(updated_at__gt=since, is_deleted=False), many=True).data
            for row, contact in zip(data["contacts"], Contact.objects.filter(updated_at__gt=since, is_deleted=False)):
                row["customer"] = str(contact.customer_id)
        if user.has_perm("forms_builder.view_testtype"):
            data["test_types"] = s.TestTypeSerializer(TestType.objects.filter(updated_at__gt=since, is_deleted=False).select_related("item"), many=True).data
        return Response(data)


# ---------------------------------------------------------------------------- clients

@extend_schema_view(get=extend_schema(parameters=[OpenApiParameter("q", str, description="Name, phone, email or GSTIN")]))
class ClientList(generics.ListCreateAPIView):
    permission_classes = [by_method(GET=("parties.view_party",), POST=("parties.add_party",))]

    def get_serializer_class(self):
        return s.ClientSerializer if self.request.method == "POST" else s.ClientListSerializer

    def get_queryset(self):
        qs = Party.objects.filter(is_deleted=False).order_by("party_name")
        q = self.request.query_params.get("q", "").strip()
        if q:
            qs = qs.filter(Q(party_name__icontains=q) | Q(party_code__icontains=q) | Q(phone_number__icontains=q) | Q(gst_number__icontains=q)
                           | Q(contacts__name__icontains=q) | Q(contacts__mobile__icontains=q)).distinct()
        return qs

    def perform_create(self, serializer):
        party = serializer.save(created_by=self.request.user, updated_by=self.request.user)
        audit.record(AuditLog.Action.CREATE, party, changes={"via": "desktop"})


class ClientDetail(generics.RetrieveUpdateAPIView):
    serializer_class = s.ClientSerializer
    permission_classes = [by_method(GET=("parties.view_party",), PATCH=("parties.change_party",), PUT=("parties.change_party",))]
    queryset = Party.objects.filter(is_deleted=False).prefetch_related("contacts")

    def perform_update(self, serializer):
        check_version(self.request, serializer.instance)
        party = serializer.save(updated_by=self.request.user)
        audit.record(AuditLog.Action.UPDATE, party, changes={k: str(v)[:100] for k, v in serializer.validated_data.items()})


class ContactList(generics.ListCreateAPIView):
    serializer_class = s.ContactSerializer
    permission_classes = [by_method(GET=("parties.view_contact",), POST=("parties.add_contact",))]
    pagination_class = None

    def get_queryset(self):
        return Contact.objects.filter(customer_id=self.kwargs["pk"], is_deleted=False).order_by("-is_primary", "name")

    def perform_create(self, serializer):
        party = get_object_or_404(Party, pk=self.kwargs["pk"], is_deleted=False)
        contact = serializer.save(customer=party, created_by=self.request.user, updated_by=self.request.user)
        audit.record(AuditLog.Action.CREATE, contact, changes={"via": "desktop"})


class ClientLedger(APIView):
    permission_classes = [needs("billing.view_reports")]

    @extend_schema(tags=["clients"], parameters=[OpenApiParameter("from", OpenApiTypes.DATE), OpenApiParameter("to", OpenApiTypes.DATE)],
                   responses={200: OpenApiTypes.OBJECT})
    def get(self, request, pk):
        from apps.ledger.models import FinancialYear
        from apps.reports import data
        party = get_object_or_404(Party, pk=pk)
        today = timezone.localdate()
        start = _date(request.query_params.get("from")) or FinancialYear.bounds(today)[0]
        end = _date(request.query_params.get("to")) or today
        ledger = data.party_ledger(party, start, end)
        return Response({
            "from": start, "to": end, "opening": ledger["opening"], "closing": ledger["closing"], "debit": ledger["debit"], "credit": ledger["credit"],
            "rows": [{"date": r["date"], "type": r["type"], "reference": r["reference"], "narration": r["narration"], "account": r["account"],
                      "debit": r["debit"], "credit": r["credit"], "balance": r["balance"]} for r in ledger["rows"]],
        })


def _date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date() if value else None
    except ValueError:
        raise exceptions.ValidationError({"date": f"Use YYYY-MM-DD, not {value!r}."})


# ---------------------------------------------------------------------------- catalogue

@extend_schema_view(get=extend_schema(parameters=[OpenApiParameter("all", str, description="1 = include inactive and unpublished")]))
class TestTypeList(generics.ListAPIView):
    serializer_class = s.TestTypeSerializer
    permission_classes = [needs("forms_builder.view_testtype")]
    pagination_class = None

    def get_queryset(self):
        qs = TestType.objects.filter(is_deleted=False).select_related("item").order_by("sort_order", "name")
        if self.request.query_params.get("all") != "1":
            qs = qs.filter(is_active=True, current_version__gt=0)
        return qs


class TestTypeDetail(generics.RetrieveAPIView):
    serializer_class = s.TestTypeSerializer
    permission_classes = [needs("forms_builder.view_testtype")]
    queryset = TestType.objects.filter(is_deleted=False).select_related("item")


# ---------------------------------------------------------------------------- samples

@extend_schema_view(get=extend_schema(parameters=[OpenApiParameter("q", str), OpenApiParameter("customer", OpenApiTypes.UUID), OpenApiParameter("status", str)]))
class RequestList(generics.ListAPIView):
    serializer_class = s.RequestListSerializer
    permission_classes = [needs("intake.view_samplerequest")]

    def get_queryset(self):
        qs = SampleRequest.objects.annotate(sample_count=Count("samples")).order_by("-submitted_at")
        p = self.request.query_params
        if p.get("q"):
            q = p["q"].strip()
            qs = qs.filter(Q(request_no__icontains=q) | Q(customer_name__icontains=q) | Q(mobile__icontains=q) | Q(samples__sample_code__icontains=q)).distinct()
        if p.get("customer"):
            qs = qs.filter(customer_id=p["customer"])
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        return qs


class RequestDetail(generics.RetrieveAPIView):
    serializer_class = s.RequestDetailSerializer
    permission_classes = [needs("intake.view_samplerequest")]
    queryset = SampleRequest.objects.annotate(sample_count=Count("samples")).prefetch_related("samples__jobs__assigned_to", "samples__jobs__sample__request")


class RegisterSamples(APIView):
    """Counter registration: creates the request, samples and test jobs exactly as a submitted form link does."""
    permission_classes = [needs("intake.add_formlink")]

    @extend_schema(tags=["samples"], request=s.RegisterSerializer, responses={201: s.RequestDetailSerializer})
    def post(self, request):
        payload = s.RegisterSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        d = payload.validated_data
        party = get_object_or_404(Party, pk=d["customer"], is_deleted=False)
        contact = get_object_or_404(Contact, pk=d["contact"], customer=party, is_deleted=False)
        materials, errors, test_types = [], {}, set()
        for i, m in enumerate(d["materials"]):
            entries = []
            for j, t in enumerate(m["tests"]):
                test_type = TestType.objects.filter(pk=t["test_type"], is_deleted=False, is_active=True).first()
                version = test_type.latest_version() if test_type else None
                if version is None:
                    errors[f"materials[{i}].tests[{j}]"] = "Unknown or unpublished test type."
                    continue
                specs = version.fields_for("intake")
                form = dynamic.form_class_for([f for f in specs if f["type"] != "file"])(data=t["values"])
                if not form.is_valid():
                    errors[f"materials[{i}].tests[{j}]"] = {k: [str(e) for e in v] for k, v in form.errors.items()}
                    continue
                test_types.add(test_type)
                entries.append(intake.TestEntry(version, dynamic.to_json([f for f in specs if f["type"] != "file"], form.cleaned_data)))
            materials.append(intake.MaterialEntry(m["material"], description=m["description"], quantity=m["quantity"], nature=m["nature"],
                                                  elements_present=m["elements_present"], safety_info=m["safety_info"], tests=entries))
        if errors:
            raise exceptions.ValidationError(errors)
        with transaction.atomic():
            link, _ = intake.create_form_link(customer=party, contact=contact, test_types=list(test_types), user=request.user,
                                              send=False, source="staff")
            req = intake.submit(link, materials, reference=d["customer_reference"], notes=d["notes"], user=request.user,
                                applicant={"applicant_category": d.get("applicant_category") or party.customer_category,
                                           "institute": party.party_name})
            if d["receive_now"]:
                if not request.user.has_perm("intake.receive_sample"):
                    raise exceptions.PermissionDenied("Your role cannot mark samples received.")
                for sample in req.samples.all():
                    intake.receive_sample(sample, request.user)
        req = RequestDetail.queryset.get(pk=req.pk)
        return Response(s.RequestDetailSerializer(req, context={"request": request}).data, status=status.HTTP_201_CREATED)


class FormLinkCreate(APIView):
    permission_classes = [needs("intake.add_formlink")]

    @extend_schema(tags=["samples"], request=s.FormLinkSerializer, responses={201: s.FormLinkResultSerializer})
    def post(self, request):
        payload = s.FormLinkSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        d = payload.validated_data
        party = get_object_or_404(Party, pk=d["customer"], is_deleted=False)
        contact = get_object_or_404(Contact, pk=d["contact"], customer=party, is_deleted=False)
        types = list(TestType.objects.filter(pk__in=d["test_types"], is_deleted=False, is_active=True, current_version__gt=0))
        if len(types) != len(set(d["test_types"])):
            raise exceptions.ValidationError({"test_types": "One of the tests is unknown or not published."})
        link, raw = intake.create_form_link(customer=party, contact=contact, test_types=types, user=request.user,
                                            hours=d.get("hours"), send=d["send"])
        return Response({"id": str(link.pk), "url": intake.form_url(raw), "expires_at": link.expires_at, "sent": d["send"]},
                        status=status.HTTP_201_CREATED)


@extend_schema_view(get=extend_schema(parameters=[OpenApiParameter("q", str), OpenApiParameter("received", str, description="0 = not yet received, 1 = received"), OpenApiParameter("in_lab", str, description="1 = received with open tests")]))
class SampleList(generics.ListAPIView):
    serializer_class = s.SampleSerializer
    permission_classes = [needs("intake.view_sample")]

    def get_queryset(self):
        qs = Sample.objects.select_related("request", "received_by").prefetch_related("jobs__assigned_to", "jobs__sample__request").order_by("-created_at")
        p = self.request.query_params
        if p.get("q"):
            q = p["q"].strip()
            qs = qs.filter(Q(sample_code__icontains=q) | Q(material__icontains=q) | Q(request__customer_name__icontains=q) | Q(request__request_no__icontains=q))
        if p.get("received") == "0":
            qs = qs.filter(received_at__isnull=True)
        elif p.get("received") == "1":
            qs = qs.filter(received_at__isnull=False)
        if p.get("in_lab") == "1":
            qs = qs.filter(received_at__isnull=False, jobs__status__in=TestJob.OPEN_STATUSES).distinct()
        return qs


class SampleDetail(generics.RetrieveAPIView):
    serializer_class = s.SampleSerializer
    permission_classes = [needs("intake.view_sample")]
    queryset = Sample.objects.select_related("request", "received_by").prefetch_related("jobs__assigned_to", "jobs__sample__request")


class SampleByCode(APIView):
    """Barcode scanner: a sample code or a job code opens the right record."""
    permission_classes = [needs("intake.view_sample")]

    @extend_schema(tags=["samples"], responses={200: s.ScanResultSerializer})
    def get(self, request, code):
        code = code.strip().upper().rstrip("/").split("/")[-1]
        sample = Sample.objects.filter(sample_code=code).first()
        if sample:
            return Response({"kind": "sample", "id": str(sample.pk), "code": sample.sample_code})
        job = TestJob.objects.filter(job_code=code).first()
        if job:
            return Response({"kind": "test", "id": str(job.pk), "code": job.job_code, "sample_id": str(job.sample_id)})
        req = SampleRequest.objects.filter(request_no=code).first()
        if req:
            return Response({"kind": "request", "id": str(req.pk), "code": req.request_no})
        raise exceptions.NotFound(f"No sample, test or request with the code {code}.")


class SampleReceive(APIView):
    permission_classes = [needs("intake.receive_sample")]

    @extend_schema(tags=["samples"], request=s.ReceiveSerializer, responses={200: s.SampleSerializer})
    def post(self, request, pk):
        sample = get_object_or_404(Sample, pk=pk)
        payload = s.ReceiveSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        already = bool(sample.received_at)
        intake.receive_sample(sample, request.user, payload.validated_data["condition"], payload.validated_data["location"])
        sample = SampleDetail.queryset.get(pk=pk)
        data = s.SampleSerializer(sample).data
        data["already_received"] = already
        return Response(data)


# ---------------------------------------------------------------------------- tests (jobs)

@extend_schema_view(get=extend_schema(parameters=[OpenApiParameter("q", str), OpenApiParameter("status", str, description="A status value, or open"), OpenApiParameter("test_type", OpenApiTypes.UUID), OpenApiParameter("customer", OpenApiTypes.UUID), OpenApiParameter("date_from", OpenApiTypes.DATE), OpenApiParameter("date_to", OpenApiTypes.DATE), OpenApiParameter("overdue", str, description="1 = overdue only"), OpenApiParameter("mine", str, description="1 = assigned to me"), OpenApiParameter("assigned_to", int), OpenApiParameter("priority", str)]))
class JobList(generics.ListAPIView):
    serializer_class = s.JobListSerializer
    permission_classes = [needs("lab.view_testjob")]

    def get_queryset(self):
        qs = TestJob.objects.filter(is_deleted=False).select_related("sample__request", "assigned_to").order_by("due_date", "job_code")
        p = self.request.query_params
        qs = queries.filter_jobs(qs, {k: p.get(k) for k in ("q", "status", "test_type", "customer", "date_from", "date_to", "overdue")})
        if p.get("mine") == "1":
            qs = qs.filter(assigned_to=self.request.user)
        if p.get("assigned_to"):
            qs = qs.filter(assigned_to_id=p["assigned_to"])
        if p.get("priority"):
            qs = qs.filter(priority=p["priority"])
        return qs


class JobDetail(generics.RetrieveAPIView):
    serializer_class = s.JobDetailSerializer
    permission_classes = [needs("lab.view_testjob")]
    queryset = TestJob.objects.filter(is_deleted=False).select_related("sample__request", "assigned_to").prefetch_related(
        "status_logs__changed_by", "attachments__file")


def _job_response(request, pk, code=200):
    job = JobDetail.queryset.get(pk=pk)
    return Response(s.JobDetailSerializer(job, context={"request": request}).data, status=code)


class JobStatus(APIView):
    permission_classes = [needs("lab.view_testjob")]  # the transition itself checks the exact permission

    @extend_schema(tags=["tests"], request=s.StatusChangeSerializer, responses={200: s.JobDetailSerializer})
    def post(self, request, pk):
        job = get_object_or_404(TestJob, pk=pk)
        check_version(request, job)
        payload = s.StatusChangeSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        d = payload.validated_data
        try:
            lab.change_status(job, d["status"], request.user, note=d["note"], report_upload=d.get("report"))
        except DjangoValidationError as error:
            raise _django_errors(error)
        return _job_response(request, pk)


class JobResults(APIView):
    permission_classes = [needs("lab.enter_results")]

    @extend_schema(tags=["tests"], request=OpenApiTypes.OBJECT, responses={200: s.JobDetailSerializer},
                   description="JSON {values: {...}, lab_notes} or multipart with field keys (files for file fields).")
    def put(self, request, pk):
        job = get_object_or_404(TestJob, pk=pk)
        check_version(request, job)
        specs = job.specs("result")
        if request.content_type.startswith("application/json"):
            values, files, notes = request.data.get("values", {}), {}, request.data.get("lab_notes")
        else:
            values, files, notes = request.data, request.FILES, request.data.get("lab_notes")
        form = dynamic.form_class_for(specs)(data=values, files=files)
        if not form.is_valid():
            raise exceptions.ValidationError({k: [str(e) for e in v] for k, v in form.errors.items()})
        uploads = {k: form.cleaned_data.get(k) for k in dynamic.file_keys(specs) if form.cleaned_data.get(k)}
        try:
            lab.save_results(job, request.user, form.cleaned_data, uploads, notes=notes)
        except DjangoValidationError as error:
            raise _django_errors(error)
        return _job_response(request, pk)


class JobAttachments(APIView):
    permission_classes = [needs("lab.enter_results")]

    @extend_schema(tags=["tests"], request={"multipart/form-data": s.AttachmentUploadSerializer}, responses={201: s.JobDetailSerializer})
    def post(self, request, pk):
        job = get_object_or_404(TestJob, pk=pk)
        payload = s.AttachmentUploadSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        try:
            stored = save_upload(payload.validated_data["file"], customer_id=job.customer_id, user=request.user)
        except DjangoValidationError as error:
            raise _django_errors(error)
        TestJobAttachment.objects.create(job=job, customer_id=job.customer_id, file=stored, kind=TestJobAttachment.Kind.RAW,
                                         visible_to_customer=payload.validated_data["visible_to_customer"],
                                         created_by=request.user, updated_by=request.user)
        audit.record(AuditLog.Action.UPDATE, job, changes={"attachment": stored.original_name})
        return _job_response(request, pk, status.HTTP_201_CREATED)


class JobAssign(APIView):
    permission_classes = [needs("lab.change_testjob")]

    @extend_schema(tags=["tests"], request=s.AssignSerializer, responses={200: s.JobDetailSerializer})
    def post(self, request, pk):
        job = get_object_or_404(TestJob, pk=pk)
        check_version(request, job)
        payload = s.AssignSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        d = payload.validated_data
        before = {"assigned_to": job.assigned_to_id, "priority": job.priority}
        if d["assigned_to"] is not None:
            job.assigned_to = get_object_or_404(User, pk=d["assigned_to"], is_active=True)
        else:
            job.assigned_to = None
        if d.get("priority"):
            job.priority = d["priority"]
        job.updated_by = request.user
        job.save(update_fields=["assigned_to", "priority", "updated_by", "updated_at"])
        audit.record(AuditLog.Action.UPDATE, job, changes={"assigned_to": [before["assigned_to"], job.assigned_to_id],
                                                           "priority": [before["priority"], job.priority]})
        return _job_response(request, pk)


# ---------------------------------------------------------------------------- dashboard and files

class LabDashboard(APIView):
    permission_classes = [needs("lab.view_testjob")]

    @extend_schema(tags=["dashboard"], responses={200: s.LabDashboardSerializer})
    def get(self, request):
        counts = queries.dashboard_counts()
        counts["on_hold"] = TestJob.objects.filter(status=TestJob.Status.ON_HOLD, is_deleted=False).count()
        workload = (TestJob.objects.filter(status__in=TestJob.OPEN_STATUSES, assigned_to__isnull=False, is_deleted=False)
                    .values("assigned_to__username").annotate(open=Count("pk"), overdue=Count("pk", filter=queries.overdue_q()))
                    .order_by("-open"))
        overdue = TestJob.objects.filter(queries.overdue_q(), is_deleted=False).select_related("sample__request", "assigned_to")[:20]
        return Response({"counts": counts, "workload": [{"username": w["assigned_to__username"], "open": w["open"], "overdue": w["overdue"]}
                                                        for w in workload],
                         "overdue": s.JobListSerializer(overdue, many=True).data})


class LiveFeed(APIView):
    """Samples in the lab with their stage, and the latest stage changes. The desktop dashboard polls it."""
    permission_classes = [needs("lab.view_testjob")]

    @extend_schema(tags=["dashboard"], responses={200: s.LiveFeedSerializer})
    def get(self, request):
        samples = [{
            "id": row["sample"].pk, "sample_code": row["sample"].sample_code, "customer_name": row["sample"].request.customer_name,
            "material": row["sample"].material, "stage_index": row["stage_index"], "stage": row["stage"],
            "last_activity": row["last_activity"],
            "tests": [{"id": j.pk, "job_code": j.job_code, "test_name": j.test_name, "status": j.status,
                       "status_label": j.get_status_display()} for j in row["jobs"]],
        } for row in queries.live_samples(limit=25)]
        return Response(s.LiveFeedSerializer({"stages": queries.STAGES, "samples": samples, "events": queries.live_events(20)}).data)


class FileLink(APIView):
    """Short-lived signed URL for a stored file (report, raw data, slip). Customer files need the matching view permission."""
    permission_classes = [needs("files.view_storedfile")]

    @extend_schema(tags=["files"], responses={200: s.FileLinkResultSerializer})
    def get(self, request, pk):
        stored = get_object_or_404(StoredFile, pk=pk)
        audit.record(AuditLog.Action.FILE_DOWNLOAD, stored, changes={"via": "desktop"})
        return Response({"url": signed_url(stored, request.build_absolute_uri("/").rstrip("/")), "name": stored.original_name,
                         "content_type": stored.content_type, "size": stored.size})
