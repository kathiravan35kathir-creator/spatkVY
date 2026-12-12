from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, ListView, UpdateView

from apps.core.exports import ExcelExportMixin

from . import dynamic
from .forms import TestFieldForm, TestTypeForm
from .models import TestField, TestType


class TestTypeListView(PermissionRequiredMixin, ExcelExportMixin, ListView):
    permission_required = "forms_builder.view_testtype"
    template_name = "forms_builder/testtype_list.html"
    context_object_name = "test_types"
    export_filename = "test-types"
    export_headers = ["Code", "Name", "Material", "Turnaround days", "Version", "Unpublished changes", "Active", "Customer fields", "Result fields"]

    def get_queryset(self):
        qs = TestType.objects.filter(is_deleted=False).annotate(
            intake_count=Count("fields", filter=Q(fields__audience="intake", fields__is_deleted=False)),
            result_count=Count("fields", filter=Q(fields__audience="result", fields__is_deleted=False))).order_by("sort_order", "name")
        if self.request.GET.get("q"):
            q = self.request.GET["q"]
            qs = qs.filter(Q(name__icontains=q) | Q(code__icontains=q) | Q(material_category__icontains=q))
        return qs

    def export_rows(self, queryset):
        for t in queryset:
            yield [t.code, t.name, t.material_category, t.turnaround_days, t.current_version, t.has_unpublished_changes, t.is_active, t.intake_count, t.result_count]

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "page_title": "Test types", "active_module": "test_types"}


class TestTypeCreateView(PermissionRequiredMixin, CreateView):
    permission_required = "forms_builder.add_testtype"
    form_class = TestTypeForm
    template_name = "forms_builder/testtype_form.html"

    def form_valid(self, form):
        form.instance.created_by = form.instance.updated_by = self.request.user
        messages.success(self.request, "Test type created. Now add its fields.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("forms_builder:detail", args=[self.object.pk])

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "page_title": "New test type", "active_module": "test_types"}


class TestTypeUpdateView(PermissionRequiredMixin, UpdateView):
    permission_required = "forms_builder.change_testtype"
    form_class = TestTypeForm
    template_name = "forms_builder/testtype_form.html"
    queryset = TestType.objects.filter(is_deleted=False)

    def form_valid(self, form):
        form.instance.updated_by = self.request.user
        if form.has_changed():
            form.instance.has_unpublished_changes = True
        messages.success(self.request, "Test type saved.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("forms_builder:detail", args=[self.object.pk])

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "page_title": f"Edit {self.object.name}", "active_module": "test_types"}


@permission_required("forms_builder.view_testtype", raise_exception=True)
def testtype_detail(request, pk):
    test_type = get_object_or_404(TestType, pk=pk, is_deleted=False)
    fields = test_type.fields.filter(is_deleted=False)
    return render(request, "forms_builder/testtype_detail.html", {
        "test_type": test_type, "page_title": test_type.name, "active_module": "test_types",
        "intake_fields": fields.filter(audience="intake"), "result_fields": fields.filter(audience="result"),
        "versions": test_type.versions.all()[:10], "field_form": TestFieldForm(test_type=test_type),
    })


@permission_required("forms_builder.change_testtype", raise_exception=True)
def field_edit(request, pk, field_pk=None):
    test_type = get_object_or_404(TestType, pk=pk, is_deleted=False)
    instance = get_object_or_404(TestField, pk=field_pk, test_type=test_type, is_deleted=False) if field_pk else TestField(test_type=test_type)
    if not field_pk and request.method == "GET":
        instance.audience = request.GET.get("audience", "intake")
        instance.sort_order = (test_type.fields.filter(is_deleted=False).count() + 1) * 10
    form = TestFieldForm(request.POST or None, instance=instance, test_type=test_type)
    if request.method == "POST" and form.is_valid():
        field = form.save(commit=False)
        field.test_type = test_type
        field.updated_by = request.user
        if not field.created_by_id:
            field.created_by = request.user
        try:
            field.full_clean(exclude=["test_type"])
        except ValidationError as error:
            form.add_error(None, error)
        else:
            field.save()
            TestType.objects.filter(pk=test_type.pk).update(has_unpublished_changes=True)
            messages.success(request, f"Field “{field.label}” saved. Publish to make it live.")
            return redirect("forms_builder:detail", pk=test_type.pk)
    return render(request, "forms_builder/field_form.html", {"form": form, "test_type": test_type, "field": instance,
                                                              "page_title": "Edit field" if field_pk else "Add field", "active_module": "test_types"})


@require_POST
@permission_required("forms_builder.change_testtype", raise_exception=True)
def field_delete(request, pk, field_pk):
    field = get_object_or_404(TestField, pk=field_pk, test_type_id=pk, is_deleted=False)
    field.is_deleted, field.updated_by = True, request.user
    field.save()
    TestType.objects.filter(pk=pk).update(has_unpublished_changes=True)
    messages.success(request, f"Field “{field.label}” removed. Old submissions keep it.")
    return redirect("forms_builder:detail", pk=pk)


@require_POST
@permission_required("forms_builder.change_testtype", raise_exception=True)
def field_move(request, pk, field_pk, direction):
    test_type = get_object_or_404(TestType, pk=pk, is_deleted=False)
    field = get_object_or_404(TestField, pk=field_pk, test_type=test_type, is_deleted=False)
    siblings = list(test_type.fields.filter(is_deleted=False, audience=field.audience).order_by("sort_order", "created_at"))
    index = siblings.index(field)
    swap = index - 1 if direction == "up" else index + 1
    if 0 <= swap < len(siblings):
        siblings[index], siblings[swap] = siblings[swap], siblings[index]
        for order, item in enumerate(siblings, start=1):
            TestField.objects.filter(pk=item.pk).update(sort_order=order * 10)
        TestType.objects.filter(pk=pk).update(has_unpublished_changes=True)
    return redirect("forms_builder:detail", pk=pk)


@require_POST
@permission_required("forms_builder.publish_testtype", raise_exception=True)
def publish(request, pk):
    test_type = get_object_or_404(TestType, pk=pk, is_deleted=False)
    try:
        version = test_type.publish(request.user)
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    else:
        messages.success(request, f"Published version {version.version}. New form links use it from now on.")
    return redirect("forms_builder:detail", pk=pk)


@permission_required("forms_builder.view_testtype", raise_exception=True)
def preview(request, pk):
    test_type = get_object_or_404(TestType, pk=pk, is_deleted=False)
    specs = [f.as_spec() for f in test_type.fields.filter(is_deleted=False)]
    intake = [s for s in specs if s["audience"] == "intake"]
    result = [s for s in specs if s["audience"] == "result"]
    return render(request, "forms_builder/preview.html", {
        "test_type": test_type, "page_title": f"Preview: {test_type.name}", "active_module": "test_types",
        "intake_form": dynamic.form_class_for(intake)(prefix="preview"), "result_form": dynamic.form_class_for(result)(prefix="result"),
    })
