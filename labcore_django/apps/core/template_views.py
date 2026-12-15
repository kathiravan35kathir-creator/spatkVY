"""Settings hub and Settings → Templates: choose, copy, customise and preview print/message templates."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import audit
from . import doc_templates as dt
from .models import AuditLog, DocumentTemplate

PREVIEW_CSP = "default-src 'none'; img-src data:; style-src 'self' 'unsafe-inline'; font-src data:; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"


def settings_home(request):
    user = request.user
    cards = [
        ("Company", "Name, address, GST, bank and UPI, numbering, logo and signature.", "core:company", user.has_perm("core.change_companyprofile")),
        ("Templates", "Designs for invoices, receipts, test reports, sample labels and customer messages.", "core:templates",
         user.has_perm("core.view_documenttemplate")),
        ("Users", "Staff logins, roles and authenticator resets.", "accounts:users", user.has_perm("auth.view_user")),
        ("Roles", "What each role can see and do.", "accounts:roles", user.has_perm("auth.view_group")),
        ("Test types", "Tests offered, their forms and prices.", "forms_builder:index", user.has_perm("forms_builder.view_testtype")),
        ("Activity log", "Who changed what, and when.", "core:audit", user.has_perm("core.view_auditlog")),
        ("Screen and text size", "Make the letters bigger or smaller on your screen. Only your login changes.", "accounts:display", True),
        ("Sign-in PIN", "Open SparkVy with a 4–6 digit PIN on your own computers; see and remove PIN devices.", "accounts:devices", True),
        ("Change my password", "Your own sign-in password.", "accounts:password_change", True),
    ]
    return render(request, "core/settings_home.html", {"cards": [c for c in cards if c[3]], "page_title": "Settings", "active_module": "settings"})


@permission_required("core.view_documenttemplate", raise_exception=True)
def template_list(request):
    rows = list(DocumentTemplate.objects.select_related("updated_by"))
    groups = []
    for family, title, text in dt.GROUPS:
        kinds = [(kind, [r for r in rows if r.kind == kind.key]) for kind in dt.KINDS.values() if kind.family == family]
        groups.append((title, text, kinds))
    return render(request, "core/template_list.html", {"groups": groups, "page_title": "Templates", "active_module": "settings"})


class TemplateForm(forms.Form):
    name = forms.CharField(max_length=80)
    design = forms.ChoiceField()

    def __init__(self, *args, template: DocumentTemplate, **kwargs):
        self.template = template
        super().__init__(*args, **kwargs)
        self.fields["design"].choices = [(k, f"{v[0]}{' – ' + v[1] if v[1] else ''}") for k, v in dt.designs_for(template.kind).items()]
        self.fields["design"].help_text = "Changing the design resets the options below to that design's defaults."
        values = template.values()
        if template.builtin:
            self.fields["name"].disabled = True
            self.fields["design"].disabled = True
        self.initial.setdefault("name", template.name)
        self.initial.setdefault("design", template.design)
        for option in dt.options_for(template.kind):
            self.fields[f"o_{option.key}"] = self._field(option)
            self.initial.setdefault(f"o_{option.key}", values.get(option.key))
        kind = dt.KINDS[template.kind]
        if kind.placeholders:
            self.placeholders = ", ".join("{" + p + "}" for p in kind.placeholders)

    @staticmethod
    def _field(option):
        common = {"label": option.label, "help_text": option.help, "required": False}
        if option.type == "bool":
            return forms.BooleanField(**common)
        if option.type == "choice":
            return forms.ChoiceField(choices=option.choices, **{**common, "required": True})
        if option.type == "colour":
            return forms.CharField(widget=forms.TextInput(attrs={"type": "color"}), max_length=7, **{**common, "required": True})
        widget = forms.Textarea(attrs={"rows": 6 if option.max_length > 500 else 3}) if option.type == "textarea" else None
        return forms.CharField(max_length=option.max_length or None, strip=False, widget=widget, **common)

    def option_fields(self):
        return [self[f"o_{o.key}"] for o in dt.options_for(self.template.kind)]

    def option_groups(self):
        """Options in sections (Look and colour, Header, Items table, ...), in a fixed order."""
        order = [dt.LOOK, dt.HEADER, dt.TABLE, dt.TOTALS, "Report sections", "Options", dt.FOOTER]
        groups = {}
        for option in dt.options_for(self.template.kind):
            groups.setdefault(option.group, []).append(self[f"o_{option.key}"])
        return sorted(groups.items(), key=lambda g: order.index(g[0]) if g[0] in order else len(order))

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        clash = DocumentTemplate.objects.filter(kind=self.template.kind, name__iexact=name).exclude(pk=self.template.pk)
        if clash.exists():
            raise forms.ValidationError("Another template of this kind already has this name.")
        return name

    def clean(self):
        cleaned = super().clean()
        self.design_changed = cleaned.get("design", self.template.design) != self.template.design
        values = {}
        for option in dt.options_for(self.template.kind):
            try:
                values[option.key] = dt.clean_value(self.template.kind, option, cleaned.get(f"o_{option.key}"))
            except ValueError as error:
                self.add_error(f"o_{option.key}", str(error))
        self.option_values = values
        return cleaned

    def apply(self, template: DocumentTemplate):
        """Copy the cleaned values onto the template (not saved). Stores only what differs from the design."""
        design = self.cleaned_data.get("design") or template.design
        template.name = self.cleaned_data.get("name") or template.name
        if self.design_changed:
            template.design, template.options = design, {}
            return template
        base = dt.defaults(template.kind, design)
        template.options = {k: v for k, v in self.option_values.items() if base.get(k) != v}
        return template


def _template(pk):
    template = get_object_or_404(DocumentTemplate, pk=pk)
    if template.kind not in dt.KINDS:
        raise Http404
    return template


@permission_required("core.view_documenttemplate", raise_exception=True)
def template_edit(request, pk):
    template = _template(pk)
    can_edit = request.user.has_perm("core.change_documenttemplate")
    form = TemplateForm(request.POST or None, template=template)
    if request.method == "POST":
        if not can_edit:
            raise PermissionDenied
        if form.is_valid():
            before = {"name": template.name, "design": template.design, "options": dict(template.options)}
            form.apply(template)
            template.updated_by = request.user
            template.save()
            audit.record(AuditLog.Action.UPDATE, template, changes={"before": before, "after": {
                "name": template.name, "design": template.design, "options": template.options}})
            if form.design_changed:
                messages.info(request, "Design changed. The options now show that design's defaults: adjust them and save again if needed.")
            else:
                messages.success(request, f"Template “{template.name}” saved.")
            return redirect("core:template_edit", pk=template.pk)
    others = DocumentTemplate.objects.filter(kind=template.kind).exclude(pk=template.pk)
    kind = dt.KINDS[template.kind]
    return render(request, "core/template_edit.html", {
        "template": template, "form": form, "can_edit": can_edit, "others": others, "kind": kind,
        "siblings": DocumentTemplate.objects.filter(kind=template.kind).order_by("-builtin", "name") if kind.family == "billing" else [],
        "swatches": dt.SWATCHES,
        "page_title": f"{template.kind_label}: {template.name}", "active_module": "settings"})


@permission_required("core.view_documenttemplate", raise_exception=True)
def template_preview(request, pk):
    """The template filled with sample data, shown in a frame on the edit page. POST previews unsaved changes."""
    template = _template(pk)
    if request.method == "POST":
        form = TemplateForm(request.POST, template=template)
        if form.is_valid():
            template = form.apply(DocumentTemplate(pk=template.pk, kind=template.kind, name=template.name,
                                                   design=template.design, options=dict(template.options), builtin=template.builtin))
        else:
            errors = "; ".join(f"{form.fields[k].label if k in form.fields else k}: {' '.join(v)}" for k, v in form.errors.items())
            return _preview_response(f"<p style='font:14px sans-serif;color:#9f302d;padding:16px'>Fix these first: {_escape(errors)}</p>")
    from .previews import render_preview
    return _preview_response(render_preview(template))


def _escape(text):
    from django.utils.html import escape
    return escape(text)


def _preview_response(html):
    response = HttpResponse(html)
    response["X-Frame-Options"] = "SAMEORIGIN"
    response["Content-Security-Policy"] = PREVIEW_CSP
    return response


@permission_required("core.view_documenttemplate", raise_exception=True)
def template_gallery(request, kind):
    """Choose a design: every template of one kind as a small live picture, with a large preview beside it."""
    if kind not in dt.KINDS or dt.KINDS[kind].family not in ("billing", "report"):
        raise Http404
    rows = list(DocumentTemplate.objects.filter(kind=kind).order_by("-is_default", "-builtin", "name"))
    if not rows:
        raise Http404
    selected = next((r for r in rows if str(r.pk) == request.GET.get("selected")), rows[0])
    designs = dt.designs_for(kind)
    for row in rows:
        row.description = designs.get(row.design, ("", ""))[1]
    return render(request, "core/template_gallery.html", {
        "kind": dt.KINDS[kind], "rows": rows, "selected": selected, "page_title": f"Choose a design: {dt.KINDS[kind].label}",
        "active_module": "settings"})


@require_POST
@permission_required("core.change_documenttemplate", raise_exception=True)
def template_make_default(request, pk):
    template = _template(pk)
    with transaction.atomic():
        DocumentTemplate.objects.filter(kind=template.kind, is_default=True).update(is_default=False)
        DocumentTemplate.objects.filter(pk=template.pk).update(is_default=True, updated_by=request.user)
    audit.record(AuditLog.Action.UPDATE, template, changes={"is_default": True})
    messages.success(request, f"“{template.name}” is now used for every {template.kind_label.lower()}.")
    if request.POST.get("back") == "list":
        return redirect("core:templates")
    if request.POST.get("back") == "gallery":
        return redirect(f"{reverse('core:template_gallery', args=[template.kind])}?selected={template.pk}")
    return redirect("core:template_edit", pk=pk)


@require_POST
@permission_required("core.add_documenttemplate", raise_exception=True)
def template_copy(request, pk):
    source = _template(pk)
    base, number = f"{source.name} (copy)", 2
    name = base
    while DocumentTemplate.objects.filter(kind=source.kind, name__iexact=name).exists():
        name, number = f"{base[:-1]} {number})", number + 1
    try:
        copy = DocumentTemplate.objects.create(kind=source.kind, name=name[:80], design=source.design, options=dict(source.options),
                                               updated_by=request.user)
    except IntegrityError:
        messages.error(request, "Could not make a copy. Try again.")
        return redirect("core:template_edit", pk=pk)
    audit.record(AuditLog.Action.CREATE, copy, changes={"copied_from": source.name})
    messages.success(request, "Copy made. Rename it and customise it below.")
    return redirect("core:template_edit", pk=copy.pk)


@require_POST
@permission_required("core.change_documenttemplate", raise_exception=True)
def template_reset(request, pk):
    template = _template(pk)
    template.options, template.updated_by = {}, request.user
    template.save(update_fields=["options", "updated_by", "updated_at"])
    audit.record(AuditLog.Action.UPDATE, template, changes={"reset": True})
    messages.success(request, f"“{template.name}” is back to its original settings.")
    return redirect("core:template_edit", pk=pk)


@require_POST
@permission_required("core.delete_documenttemplate", raise_exception=True)
def template_delete(request, pk):
    template = _template(pk)
    if template.builtin or template.is_default:
        messages.error(request, "Built-in templates and the one in use cannot be deleted. Make another template the default first.")
        return redirect("core:template_edit", pk=pk)
    audit.record(AuditLog.Action.DELETE, template, changes={"name": template.name, "design": template.design, "options": template.options})
    template.delete()
    messages.success(request, "Template deleted.")
    return redirect("core:templates")
