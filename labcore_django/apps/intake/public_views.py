"""Customer-facing sample form at portal.<domain>/f/<token>/ (no login; token is the credential)."""
from django.conf import settings
from django.core.cache import cache
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from apps.core import context
from apps.core.models import CompanyProfile
from apps.forms_builder import dynamic
from apps.forms_builder.models import TestType

from . import public_forms as pf
from . import services

DONE_SESSION_KEY = "intake_last_submission"


def _rate_limited(request) -> bool:
    key = f"svy:form-rate:{context.client_ip(request)}"
    count = cache.get_or_set(key, 0, timeout=60)
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=60)
        count = 1
    return count > settings.PUBLIC_FORM_RATE_LIMIT_PER_MINUTE


def _no_referrer(response):
    # "same-origin": the token URL never leaks to another site, but the form's own
    # POST still carries a real Origin header. "no-referrer" makes browsers send
    # "Origin: null", which Django's CSRF check rejects.
    response["Referrer-Policy"] = "same-origin"
    response["Cache-Control"] = "no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _unavailable(request, error):
    return _no_referrer(render(request, "intake/public/unavailable.html", {"reason": error.reason, "page_title": "Link unavailable"}, status=error.status))


def _allowed_types(link):
    types = TestType.objects.filter(is_active=True, is_deleted=False, current_version__gt=0) if link.allow_add_forms else link.test_types.all()
    return pf.published_versions(types)


def _templates(allowed):
    """Blank blocks per test type, cloned by JavaScript when the customer taps "Add test"."""
    out = []
    for type_id, (test_type, version) in allowed.items():
        specs = version.fields_for("intake")
        out.append({"id": type_id, "test_type": test_type, "form": dynamic.form_class_for(specs)(prefix="__P__")})
    return out


@never_cache
def public_form(request, token):
    if _rate_limited(request):
        return _no_referrer(render(request, "intake/public/unavailable.html", {"reason": "Too many requests. Please wait a minute and try again.", "page_title": "Please wait"}, status=429))
    try:
        link = services.resolve(token)
    except services.LinkUnavailable as error:
        return _unavailable(request, error)
    allowed = _allowed_types(link)
    details = pf.RequestDetailsForm(request.POST or None, request.FILES or None, initial=pf.initial_details(link))
    errors = []
    if request.method == "POST":
        blocks, errors = pf.bound_blocks(request.POST, request.FILES, allowed)
        if not errors and details.is_valid() and pf.blocks_valid(blocks):
            materials = []
            for block in blocks:
                cd = block.form.cleaned_data
                entry = services.MaterialEntry(cd["material"], cd["description"], cd["quantity"], nature=cd["nature"],
                                               elements_present=cd["elements_present"], safety_info=cd["safety_info"])
                for test in block.tests:
                    file_keys = dynamic.file_keys(test.specs)
                    entry.tests.append(services.TestEntry(
                        version=test.version, data=dynamic.to_json(test.specs, test.form.cleaned_data),
                        files={k: test.form.cleaned_data[k] for k in file_keys if test.form.cleaned_data.get(k)}))
                materials.append(entry)
            try:
                d = details.cleaned_data
                sample_request = services.submit(
                    link, materials, reference=d["customer_reference"], notes=d["notes"], applicant=details.applicant(),
                    payment_reference=d["payment_reference"], payment_amount=d["payment_amount"], payment_slip=d["payment_slip"])
            except services.LinkUnavailable as error:
                return _unavailable(request, error)
            request.session[DONE_SESSION_KEY] = {
                "request_no": sample_request.request_no, "customer_name": sample_request.customer_name,
                "samples": [{"code": s.sample_code, "material": s.material, "tests": [j.test_name for j in s.jobs.all()]}
                            for s in sample_request.samples.all().prefetch_related("jobs")],
            }
            return redirect("intake_public:done")
        if not errors:
            errors.append("Please correct the highlighted fields. If you attached files, attach them again.")
    else:
        services.mark_opened(link)
        blocks = pf.initial_blocks(link, allowed)
    next_material = max([b.index for b in blocks], default=-1) + 1
    return _no_referrer(render(request, "intake/public/form.html", {
        "link": link, "blocks": blocks, "details": details, "errors": errors, "templates": _templates(allowed),
        "material_template": pf.MaterialForm(prefix="m__M__"), "next_material": next_material,
        "company": CompanyProfile.get(), "page_title": "Sample analysis request",
    }))


@never_cache
def done(request):
    data = request.session.get(DONE_SESSION_KEY)
    if not data:
        return redirect("portal-home")
    return _no_referrer(render(request, "intake/public/done.html", {"data": data, "company": CompanyProfile.get(), "page_title": "Request submitted"}))
