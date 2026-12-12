from django.conf import settings

from . import context


class SecurityHeadersMiddleware:
    """Adds the Content-Security-Policy and Permissions-Policy headers."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", settings.CONTENT_SECURITY_POLICY)
        response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
        return response


class RequestContextMiddleware:
    """Records who is acting (staff user, customer or public) for audit logging."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        ctx = context.RequestContext(
            actor_type="public", actor_label="anonymous",
            ip=context.client_ip(request), user_agent=request.META.get("HTTP_USER_AGENT", "")[:255],
        )
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            ctx.actor_type, ctx.actor_id, ctx.actor_label = "staff", str(user.pk), user.get_username()
        token = context.set_current(ctx)
        request.svy_context = ctx
        try:
            return self.get_response(request)
        finally:
            context.reset(token)
