"""Kept apart from the auth views: DRF imports this while it is still loading (no APIView imports here)."""
from django.conf import settings
from rest_framework import exceptions
from rest_framework_simplejwt.authentication import JWTAuthentication


class StaffJWTAuthentication(JWTAuthentication):
    """Bearer token -> active staff user whose token passed the second factor. Also tags the audit context."""

    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return None
        user, token = result
        if not user.is_active:
            raise exceptions.AuthenticationFailed("This account is disabled.", code="user_inactive")
        if settings.OTP_REQUIRED and not token.get("otp"):
            raise exceptions.AuthenticationFailed("Sign in with your authenticator code.", code="otp_required")
        ctx = getattr(request._request, "svy_context", None)
        if ctx is not None:
            ctx.actor_type, ctx.actor_id, ctx.actor_label = "staff", str(user.pk), user.get_username()
        return user, token


try:  # describe the Bearer scheme in the OpenAPI spec (NSwag reads it for the desktop client)
    from drf_spectacular.extensions import OpenApiAuthenticationExtension

    class StaffJWTScheme(OpenApiAuthenticationExtension):
        target_class = "apps.api.authentication.StaffJWTAuthentication"
        name = "bearer"

        def get_security_definition(self, auto_schema):
            return {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
except ImportError:  # pragma: no cover
    pass
