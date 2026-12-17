import time
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.http import HttpResponseRedirect
from django.urls import reverse


class FirstRunMiddleware:
    """Installed copy only (desktop settings): until an owner exists, every page leads to the setup page."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .first_run import needs_setup
        setup_url = reverse("accounts:setup")
        static = settings.STATIC_URL if settings.STATIC_URL.startswith("/") else "/" + settings.STATIC_URL
        if request.path.startswith((setup_url, static, "/healthz")) or not needs_setup():
            return self.get_response(request)
        return HttpResponseRedirect(setup_url)


class LoginRequiredMiddleware:
    """Deny by default on the admin host: every page needs a logged-in, OTP-verified staff user."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        public = (reverse("accounts:login"), reverse("accounts:setup"), settings.STATIC_URL if settings.STATIC_URL.startswith("/") else "/" + settings.STATIC_URL, "/files/signed/", "/healthz", "/api/v1/",
                  "/integrations/webhooks/")  # payment-gateway callbacks: no session, every call is HMAC-verified
        path = request.path
        if path.startswith(public):
            return self.get_response(request)
        if not request.user.is_authenticated:
            return HttpResponseRedirect(f"{reverse(settings.LOGIN_URL)}?{urlencode({'next': request.get_full_path()})}")
        if settings.OTP_REQUIRED and not request.user.is_verified():
            otp_paths = (reverse("accounts:otp_verify"), reverse("accounts:otp_setup"), reverse("accounts:logout"))
            if not path.startswith(otp_paths):
                from django_otp import user_has_device
                target = "accounts:otp_verify" if user_has_device(request.user) else "accounts:otp_setup"
                return HttpResponseRedirect(f"{reverse(target)}?{urlencode({'next': request.get_full_path()})}")
        if not path.startswith((reverse("accounts:password_change"), reverse("accounts:logout"))):
            from .models import must_change_password
            if must_change_password(request.user):
                return HttpResponseRedirect(reverse("accounts:password_change"))
        return self.get_response(request)


class IdleTimeoutMiddleware:
    """Logs staff out after SESSION_IDLE_TIMEOUT_SECONDS without a request."""
    KEY = "svy_last_seen"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            now = int(time.time())
            last = request.session.get(self.KEY)
            if last and now - last > settings.SESSION_IDLE_TIMEOUT_SECONDS:
                logout(request)
                messages.info(request, "You were signed out after a period of inactivity.")
                return HttpResponseRedirect(reverse(settings.LOGIN_URL))
            request.session[self.KEY] = now
        return self.get_response(request)
