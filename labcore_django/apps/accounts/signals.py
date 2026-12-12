from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from apps.core import audit, context
from apps.core.models import AuditLog


def _ctx(request, user=None, label=""):
    ip = context.client_ip(request) if request is not None else None
    agent = request.META.get("HTTP_USER_AGENT", "")[:255] if request is not None else ""
    return context.RequestContext(
        actor_type="staff" if user else "public",
        actor_id=str(user.pk) if user else "",
        actor_label=(user.get_username() if user else label or "anonymous"),
        ip=ip, user_agent=agent,
    )


@receiver(user_logged_in, dispatch_uid="svy-audit-login")
def on_login(sender, request, user, **kwargs):
    audit.record(AuditLog.Action.LOGIN_OK, user, ctx=_ctx(request, user))


@receiver(user_logged_out, dispatch_uid="svy-audit-logout")
def on_logout(sender, request, user, **kwargs):
    if user is not None:
        audit.record(AuditLog.Action.LOGOUT, user, ctx=_ctx(request, user))


@receiver(user_login_failed, dispatch_uid="svy-audit-login-failed")
def on_login_failed(sender, credentials, request=None, **kwargs):
    username = str(credentials.get("username", ""))[:150]
    audit.record(AuditLog.Action.LOGIN_FAIL, object_type="auth.user", object_label=username, ctx=_ctx(request, label=username))
