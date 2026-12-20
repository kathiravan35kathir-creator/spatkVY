import secrets

import segno
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.contrib import messages
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.contrib.auth.models import Group
from django.contrib.auth.views import LoginView
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import CreateView, ListView, UpdateView
from django_otp import login as otp_login
from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.core import audit
from apps.core.exports import ExcelExportMixin
from apps.core.models import AuditLog

from django.contrib.auth import update_session_auth_hash
from . import pin
from .forms import OTPTokenForm, OwnPasswordChangeForm, PinForm, PinSetupForm, RoleForm, StaffUserForm
from .models import must_change_password, set_must_change_password
from .roles import role_of

User = get_user_model()
MAX_OTP_FAILURES = 5


class StaffLoginView(LoginView):
    """Password sign-in, or the PIN screen when this browser was set up for PIN sign-in (?password=1 skips it)."""
    template_name = "registration/login.html"
    redirect_authenticated_user = True

    def get(self, request, *args, **kwargs):
        device = pin.web_device(request)
        if device and not request.GET.get("password") and not request.user.is_authenticated:
            return render(request, "accounts/pin_login.html", {"device": device, "form": PinForm(), "next": request.GET.get("next", ""),
                                                                 "page_title": "Sign in with PIN"})
        return super().get(request, *args, **kwargs)


class PinLoginView(View):
    """Open SparkVy with the PIN on a browser that was set up after a full sign-in."""
    def post(self, request):
        device = pin.web_device(request)
        if device is None:
            response = redirect(f"{reverse('accounts:login')}?password=1")
            response.delete_cookie(pin.COOKIE)
            messages.info(request, "This browser is no longer set up for PIN sign-in. Sign in with your password and authenticator.")
            return response
        form = PinForm(request.POST)
        ok, left = (pin.check(device, request.POST.get("pin", "")) if form.is_valid() else (False, None))
        if ok:
            from django.contrib.auth import login
            user = device.user
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            totp = pin.verified_totp_device(user)
            if totp is not None:
                otp_login(request, totp)
            elif settings.OTP_REQUIRED:
                logout(request)
                return redirect(f"{reverse('accounts:login')}?password=1")
            audit.record(AuditLog.Action.LOGIN_OK, user, changes={"via": "web PIN"})
            return redirect(_next_url(request))
        if left is not None:
            audit.record(AuditLog.Action.LOGIN_FAIL, device.user, changes={"via": "web PIN"})
            if left == 0:
                response = redirect(f"{reverse('accounts:login')}?password=1")
                response.delete_cookie(pin.COOKIE)
                messages.error(request, "Too many wrong PINs. Sign in with your password and authenticator, then set a new PIN.")
                return response
            form.add_error("pin", f"Wrong PIN. {left} {'try' if left == 1 else 'tries'} left before PIN sign-in is turned off.")
        return render(request, "accounts/pin_login.html", {"device": device, "form": form, "next": request.POST.get("next", ""),
                                                             "page_title": "Sign in with PIN"})


class PinForgetView(View):
    """"Not you? / Use password": stop PIN sign-in on this browser."""
    def post(self, request):
        device = pin.web_device(request)
        if device:
            pin.revoke(device, "Removed from the sign-in page")
        response = redirect(f"{reverse('accounts:login')}?password=1")
        response.delete_cookie(pin.COOKIE)
        return response


class PinSetupView(View):
    """Set (or change) the PIN for this browser. Needs a full sign-in, which the middleware already enforces."""
    template_name = "accounts/pin_setup.html"

    def get(self, request):
        return render(request, self.template_name, self._ctx(request, PinSetupForm()))

    def post(self, request):
        if request.POST.get("skip"):
            response = redirect(_next_url(request))
            response.set_cookie(pin.SKIP_COOKIE, "1", max_age=30 * 86400, httponly=True, samesite="Lax", secure=settings.SESSION_COOKIE_SECURE)
            return response
        form = PinSetupForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, self._ctx(request, form))
        old = pin.web_device(request)
        if old and old.user_id == request.user.pk:
            pin.revoke(old, "Replaced by a new PIN")
        agent = request.META.get("HTTP_USER_AGENT", "")
        label = next((name for key, name in (("Edg/", "Edge"), ("Chrome/", "Chrome"), ("Firefox/", "Firefox"), ("Safari/", "Safari")) if key in agent), "Browser")
        device, credential = pin.create(request.user, pin.TrustedDevice.Kind.WEB, form.cleaned_data["pin1"], f"{label} on {request.META.get('REMOTE_ADDR', '')}")
        audit.record(AuditLog.Action.CREATE, device, changes={"event": "PIN set", "kind": "web"})
        messages.success(request, f"PIN set. On this browser you can now sign in with just your PIN for {pin.device_days()} days.")
        response = redirect(_next_url(request))
        pin.set_cookie(response, credential)
        return response

    @staticmethod
    def _ctx(request, form):
        return {"form": form, "next": request.GET.get("next") or request.POST.get("next", ""), "offer": request.GET.get("offer"),
                "has_pin": pin.web_device(request) is not None, "days": pin.device_days(), "page_title": "Sign-in PIN"}


class MyDevicesView(View):
    """Your PIN devices: see where you can sign in with a PIN and remove any of them."""
    def get(self, request):
        devices = pin.TrustedDevice.objects.filter(user=request.user)[:30]
        current = pin.web_device(request)
        return render(request, "accounts/devices.html", {"devices": devices, "current": current, "days": pin.device_days(),
                                                          "page_title": "Sign-in PIN and devices", "active_module": "settings"})

    def post(self, request):
        try:
            device = pin.TrustedDevice.objects.get(pk=request.POST.get("device"), user=request.user)
        except (pin.TrustedDevice.DoesNotExist, ValueError, ValidationError):
            raise Http404
        pin.revoke(device, "Removed by the user")
        audit.record(AuditLog.Action.UPDATE, device, changes={"event": "PIN device removed"})
        messages.success(request, "Device removed. It needs your password and authenticator next time.")
        return redirect("accounts:devices")


class UserDeviceRevokeView(PermissionRequiredMixin, View):
    """Owner removes a staff member's PIN device (lost laptop, person left)."""
    permission_required = "auth.change_user"

    def post(self, request, pk, device_id):
        device = get_object_or_404(pin.TrustedDevice, pk=device_id, user_id=pk)
        pin.revoke(device, f"Removed by {request.user.username}")
        audit.record(AuditLog.Action.UPDATE, device, changes={"event": "PIN device removed by owner"})
        messages.success(request, "Device removed.")
        return redirect("accounts:user_edit", pk=pk)


def _next_url(request):
    target = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return target
    return reverse(settings.LOGIN_REDIRECT_URL)


def _otp_failed(request):
    audit.record(AuditLog.Action.OTP_FAIL, request.user)
    failures = request.session.get("svy_otp_failures", 0) + 1
    request.session["svy_otp_failures"] = failures
    if failures >= MAX_OTP_FAILURES:
        logout(request)
        messages.error(request, "Too many incorrect codes. Please sign in again.")
        return redirect(settings.LOGIN_URL)
    return None


class OTPSetupView(View):
    """First login: link an authenticator app, confirm one code, then show backup codes once."""
    template_name = "accounts/otp_setup.html"

    def _device(self, user):
        device = TOTPDevice.objects.filter(user=user, confirmed=False).first()
        return device or TOTPDevice.objects.create(user=user, name="Authenticator app", confirmed=False)

    def get(self, request):
        if TOTPDevice.objects.filter(user=request.user, confirmed=True).exists():
            return redirect("accounts:otp_verify")
        device = self._device(request.user)
        return render(request, self.template_name, self._context(device, OTPTokenForm()))

    def _context(self, device, form):
        qr = segno.make(device.config_url, error="m").svg_inline(scale=5, dark="#0f172a")
        import base64
        secret = base64.b32encode(device.bin_key).decode()
        return {"form": form, "qr_svg": qr, "secret": " ".join(secret[i:i + 4] for i in range(0, len(secret), 4)), "page_title": "Set up sign-in codes"}

    def post(self, request):
        if TOTPDevice.objects.filter(user=request.user, confirmed=True).exists():
            return redirect("accounts:otp_verify")
        device = self._device(request.user)
        form = OTPTokenForm(request.POST)
        if form.is_valid() and device.verify_token(form.cleaned_data["token"]):
            device.confirmed = True
            device.save()
            static, _ = StaticDevice.objects.get_or_create(user=request.user, name="Backup codes")
            static.token_set.all().delete()
            codes = [secrets.token_hex(4) for _ in range(8)]
            for code in codes:
                static.token_set.create(token=code)
            otp_login(request, device)
            audit.record(AuditLog.Action.OTP_OK, request.user, changes={"event": "authenticator linked"})
            return render(request, "accounts/backup_codes.html", {"codes": codes, "next": _next_url(request), "page_title": "Backup codes"})
        if form.is_valid():
            form.add_error("token", "That code is not correct. Check the time on your phone and try again.")
            failed = _otp_failed(request)
            if failed:
                return failed
        return render(request, self.template_name, self._context(device, form))


class OTPVerifyView(View):
    template_name = "accounts/otp_verify.html"

    def get(self, request):
        return render(request, self.template_name, {"form": OTPTokenForm(), "next": request.GET.get("next", ""), "page_title": "Enter code"})

    def post(self, request):
        form = OTPTokenForm(request.POST)
        if form.is_valid():
            token = form.cleaned_data["token"]
            for device in list(TOTPDevice.objects.filter(user=request.user, confirmed=True)) + list(StaticDevice.objects.filter(user=request.user, confirmed=True)):
                if device.verify_is_allowed()[0] and device.verify_token(token):
                    otp_login(request, device)
                    request.session.pop("svy_otp_failures", None)
                    audit.record(AuditLog.Action.OTP_OK, request.user, changes={"device": device.name})
                    if not pin.web_device(request) and not request.COOKIES.get(pin.SKIP_COOKIE):
                        from urllib.parse import urlencode
                        return redirect(f"{reverse('accounts:pin_setup')}?{urlencode({'offer': 1, 'next': _next_url(request)})}")
                    return redirect(_next_url(request))
            form.add_error("token", "That code is not correct, or too many attempts were made. Wait a minute and try again.")
            failed = _otp_failed(request)
            if failed:
                return failed
        return render(request, self.template_name, {"form": form, "next": request.POST.get("next", ""), "page_title": "Enter code"})


class PasswordChangeView(View):
    """Change your own password. Forced after sign-in while the password is one someone else chose."""
    template_name = "accounts/password_change.html"

    def get(self, request):
        return render(request, self.template_name, self._context(request, OwnPasswordChangeForm(request.user)))

    def post(self, request):
        form = OwnPasswordChangeForm(request.user, request.POST)
        if not form.is_valid():
            return render(request, self.template_name, self._context(request, form))
        user = form.save()
        update_session_auth_hash(request, user)  # stay signed in here; other sessions of this user end
        set_must_change_password(user, False)
        pin.revoke_all(user, "Password changed")
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
        for token in OutstandingToken.objects.filter(user=user).exclude(blacklistedtoken__isnull=False):
            BlacklistedToken.objects.get_or_create(token=token)  # desktop sessions must sign in with the new password
        audit.record(AuditLog.Action.UPDATE, user, changes={"password": "changed by the user"})
        messages.success(request, "Password changed.")
        return redirect("core:dashboard")

    @staticmethod
    def _context(request, form):
        return {"form": form, "forced": must_change_password(request.user), "page_title": "Change password"}


class UserListView(PermissionRequiredMixin, ExcelExportMixin, ListView):
    permission_required = "auth.view_user"
    template_name = "accounts/user_list.html"
    context_object_name = "users"
    export_filename = "staff-users"
    export_headers = ["Username", "Name", "Email", "Role", "Active", "Authenticator linked", "Last login"]

    def get_queryset(self):
        return User.objects.order_by("username").prefetch_related("groups")

    def export_rows(self, queryset):
        linked = set(TOTPDevice.objects.filter(confirmed=True).values_list("user_id", flat=True))
        for user in queryset:
            yield [user.username, user.get_full_name(), user.email, role_of(user), user.is_active, user.pk in linked, user.last_login]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        linked = set(TOTPDevice.objects.filter(confirmed=True).values_list("user_id", flat=True))
        context.update(page_title="Staff users", active_module="users",
                       rows=[(u, role_of(u), u.pk in linked) for u in context["users"]])
        return context


class UserCreateView(PermissionRequiredMixin, CreateView):
    permission_required = "auth.add_user"
    form_class = StaffUserForm
    template_name = "accounts/user_form.html"
    success_url = reverse_lazy("accounts:users")

    def form_valid(self, form):
        messages.success(self.request, "Staff user created. Give them the username and password: at first sign-in they link an "
                                       "authenticator app and then choose their own password.")
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "page_title": "Add staff user", "active_module": "users"}


class UserUpdateView(PermissionRequiredMixin, UpdateView):
    permission_required = "auth.change_user"
    form_class = StaffUserForm
    template_name = "accounts/user_form.html"
    success_url = reverse_lazy("accounts:users")

    def get_queryset(self):
        return User.objects.all()

    def form_valid(self, form):
        if form.instance.pk == self.request.user.pk and (not form.cleaned_data["is_active"] or form.cleaned_data["role"] != "Owner") and not self.request.user.is_superuser:
            form.add_error("role", "You cannot remove your own Owner access or deactivate yourself.")
            return self.form_invalid(form)
        messages.success(self.request, "Staff user updated.")
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "page_title": "Edit staff user", "active_module": "users",
                "devices": pin.TrustedDevice.objects.filter(user=self.object, revoked_at__isnull=True)}


class UserResetOTPView(PermissionRequiredMixin, View):
    permission_required = "auth.change_user"

    def post(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        TOTPDevice.objects.filter(user=user).delete()
        StaticDevice.objects.filter(user=user).delete()
        audit.record(AuditLog.Action.UPDATE, user, changes={"authenticator": ["linked", "reset"]})
        messages.success(request, f"Authenticator reset for {user.username}. They will set it up again at next sign-in.")
        return redirect("accounts:users")


# --------------------------------------------------------------------------- roles (PLAN v2 §3.1)

class RoleListView(PermissionRequiredMixin, View):
    permission_required = "auth.view_group"

    def get(self, request):
        from .models import role_groups
        from .modules import ACTIONS, MODULES, grid_for_permissions
        rows = []
        for group in role_groups().prefetch_related("permissions__content_type").select_related("role_profile"):
            codes = {f"{p.content_type.app_label}.{p.codename}" for p in group.permissions.all()}
            grid = grid_for_permissions(codes)
            summary = [f"{MODULES[m][0]}: {', '.join(a)}" for m, a in grid.items() if a]
            rows.append((group, group.role_profile, summary, group.user_set.filter(is_active=True).count()))
        return render(request, "accounts/role_list.html", {"rows": rows, "page_title": "Roles", "active_module": "roles", "actions": ACTIONS})


class RoleEditView(PermissionRequiredMixin, View):
    permission_required = "auth.change_group"

    def _group(self, pk):
        if pk is None:
            return None
        group = get_object_or_404(Group.objects.select_related("role_profile"), pk=pk, role_profile__isnull=False)
        if group.role_profile.is_system:
            raise PermissionDenied("System roles are kept in code and cannot be edited.")
        return group

    def get(self, request, pk=None):
        group = self._group(pk)
        return self._render(request, RoleForm(group=group), group)

    def post(self, request, pk=None):
        group = self._group(pk)
        if pk is None and not request.user.has_perm("auth.add_group"):
            raise PermissionDenied
        form = RoleForm(request.POST, group=group)
        if form.is_valid():
            before = sorted(group.permissions.values_list("codename", flat=True)) if group else []
            saved = form.save()
            audit.record(AuditLog.Action.UPDATE if group else AuditLog.Action.CREATE, saved,
                         changes={"permissions": [len(before), saved.permissions.count()], "grid": form.grid()})
            messages.success(request, f"Role {saved.name} saved. Users with this role get the change at their next request.")
            return redirect("accounts:roles")
        return self._render(request, form, group)

    def _render(self, request, form, group):
        from .modules import ACTION_LABELS, ACTIONS
        return render(request, "accounts/role_form.html", {"form": form, "group": group, "actions": [ACTION_LABELS[a] for a in ACTIONS],
                                                           "page_title": f"Edit role {group.name}" if group else "New role", "active_module": "roles"})


def display_settings(request):
    """Every signed-in person chooses their own text size; it is stored on their profile and applied on every page."""
    from .models import StaffProfile
    if not request.user.is_authenticated:
        return redirect("accounts:login")
    profile, _ = StaffProfile.objects.get_or_create(user=request.user)
    if request.method == "POST":
        size, theme = request.POST.get("text_size", ""), request.POST.get("theme", "")
        changed = []
        if size in StaffProfile.TextSize.values:
            profile.text_size = size
            changed.append("text_size")
        if theme in StaffProfile.Theme.values:
            profile.theme = theme
            changed.append("theme")
        if changed:
            profile.save(update_fields=changed)
            messages.success(request, "Screen settings saved.")
        return redirect("accounts:display")
    return render(request, "accounts/display_settings.html", {
        "page_title": "Screen and text size", "active_module": "settings", "current": profile.text_size,
        "choices": StaffProfile.TextSize.choices, "current_theme": profile.theme, "themes": StaffProfile.Theme.choices})


def set_theme(request):
    """The light/dark switch in the user menu: saves the choice on the person's profile and returns to the same page."""
    from django.utils.http import url_has_allowed_host_and_scheme
    from .models import StaffProfile
    if request.method != "POST" or not request.user.is_authenticated:
        return redirect("core:dashboard")
    theme = request.POST.get("theme", "")
    if theme in StaffProfile.Theme.values:
        StaffProfile.objects.update_or_create(user=request.user, defaults={"theme": theme})
    back = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        back = "/"
    return redirect(back)
