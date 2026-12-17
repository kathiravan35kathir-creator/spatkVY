"""First-run setup for the installed copy (config/settings/desktop.py): name the lab and create the owner.

Open only while settings.FIRST_RUN_SETUP is on, no active owner exists yet, and the browser is on this
PC itself, so nobody else on the office network can claim the owner login first.
"""
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.models import Group
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from apps.core import audit
from apps.core.models import CompanyProfile

from .roles import OWNER, sync_roles

LOOPBACK = {"127.0.0.1", "::1"}
_done = False  # once an owner exists it never stops existing for this process (owners cannot remove the last owner)


def needs_setup() -> bool:
    global _done
    if _done or not getattr(settings, "FIRST_RUN_SETUP", False):
        return False
    User = get_user_model()
    _done = User.objects.filter(is_active=True).filter(groups__name=OWNER).exists() or User.objects.filter(is_active=True, is_superuser=True).exists()
    return not _done


def from_this_pc(request) -> bool:
    return request.META.get("REMOTE_ADDR") in LOOPBACK


class SetupForm(forms.Form):
    lab_name = forms.CharField(label="Lab / company name", max_length=180, help_text="Printed on invoices and reports. You can change it later in Settings.")
    full_name = forms.CharField(label="Your name", max_length=150)
    username = forms.CharField(label="Owner username", max_length=150, help_text="You sign in with this.")
    email = forms.EmailField(label="Email (optional)", required=False)
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(label="Password again", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean_username(self):
        name = self.cleaned_data["username"].strip()
        if get_user_model().objects.filter(username__iexact=name).exists():
            raise forms.ValidationError("That username is taken.")
        return name

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The two passwords are different.")
        elif p1:
            first, _, last = (data.get("full_name") or "").partition(" ")
            probe = get_user_model()(username=data.get("username", ""), email=data.get("email", ""), first_name=first, last_name=last)
            try:
                password_validation.validate_password(p1, probe)
            except forms.ValidationError as error:
                self.add_error("password1", error)
        return data


def setup(request):
    if not needs_setup():
        raise Http404
    if not from_this_pc(request):
        return HttpResponse("SparkVy is not set up yet. Finish the setup on the computer where SparkVy is installed.", status=403, content_type="text/plain")
    form = SetupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            sync_roles()
            first, _, last = d["full_name"].strip().partition(" ")
            user = get_user_model().objects.create_user(d["username"], d["email"], d["password1"], first_name=first, last_name=last.strip())
            user.groups.add(Group.objects.get(name=OWNER))
            profile = CompanyProfile.get()
            profile.legal_name = d["lab_name"].strip()
            profile.short_name = d["lab_name"].strip()[:60]
            profile.save(update_fields=["legal_name", "short_name"])
            audit.record(audit.AuditLog.Action.CREATE, user, changes={"setup": "Owner created at first-run setup"})
        global _done
        _done = True
        messages.success(request, "SparkVy is ready. Sign in with the username and password you just chose.")
        return redirect(reverse("accounts:login"))
    return render(request, "accounts/setup.html", {"form": form, "page_title": "Set up SparkVy"})
