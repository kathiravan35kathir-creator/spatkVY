"""Per-request context (actor, IP) available to services and signal handlers."""
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass
class RequestContext:
    actor_type: str = "system"
    actor_id: str = ""
    actor_label: str = "system"
    ip: str | None = None
    user_agent: str = ""


_current: ContextVar[RequestContext | None] = ContextVar("svy_request_context", default=None)


def current() -> RequestContext:
    return _current.get() or RequestContext()


def set_current(ctx: RequestContext):
    return _current.set(ctx)


def reset(token) -> None:
    _current.reset(token)


def client_ip(request) -> str | None:
    """Client IP. Behind Caddy the real address is the last proxy-added X-Forwarded-For hop."""
    from django.conf import settings
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    hops = [h.strip() for h in forwarded.split(",") if h.strip()]
    count = getattr(settings, "AXES_IPWARE_PROXY_COUNT", 0)
    if count and len(hops) >= count:
        return hops[-count]
    return request.META.get("REMOTE_ADDR")
