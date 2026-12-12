from .models import CompanyProfile


def shell_context(request):
    try:
        profile = CompanyProfile.get()
        name, short = profile.legal_name, profile.short_name
    except Exception:  # database not migrated yet
        name, short = "SparkVy Advanced Research & Innovations", "SparkVy"
    data = {"company_name": name, "app_name": short}
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        from apps.accounts.roles import role_of
        data["staff_role"] = role_of(user)
    return data
