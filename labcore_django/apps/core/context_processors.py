from django.core.cache import cache
from django.templatetags.static import static

from .models import CompanyProfile


def _logo_uri(profile) -> str:
    """The uploaded company logo for the sidebar and sign-in page, inlined (the file store is private).
    Cached per file id; logos over 300 KB are skipped so pages stay light."""
    if not profile.logo_id:
        return static("img/sparkvy-mark.svg")
    key = f"company-logo-uri:{profile.logo_id}"
    uri = cache.get(key)
    if uri is None:
        from apps.billing.pdf import _file_data_uri
        uri = _file_data_uri(profile.logo)
        uri = uri if len(uri) < 400_000 else ""
        cache.set(key, uri, 3600)
    return uri


def shell_context(request):
    try:
        profile = CompanyProfile.get()
        name, short = profile.legal_name, profile.short_name
        logo = _logo_uri(profile)
    except Exception:  # database not migrated yet
        name, short, logo = "SparkVy Advanced Research & Innovations", "SparkVy", static("img/sparkvy-mark.svg")
    data = {"company_name": name, "app_name": short, "company_logo": logo}
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        from apps.accounts.roles import role_of
        data["staff_role"] = role_of(user)
        from apps.accounts.models import display_of
        data["text_size"], data["theme"] = display_of(user)
    return data
