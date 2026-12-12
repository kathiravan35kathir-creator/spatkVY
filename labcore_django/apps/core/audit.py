"""Audit logging helpers. Model changes are captured automatically by signals (signals.py)."""
from decimal import Decimal
import datetime
import uuid

from . import context
from .models import AuditLog


def _plain(value):
    if isinstance(value, (Decimal, uuid.UUID)):
        return str(value)
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def record(action, obj=None, *, changes=None, object_type="", object_id="", object_label="", ctx=None):
    ctx = ctx or context.current()
    if obj is not None:
        object_type = object_type or f"{obj._meta.app_label}.{obj._meta.model_name}"
        object_id = object_id or str(obj.pk)
        object_label = object_label or str(obj)[:200]
    return AuditLog.objects.create(
        actor_type=ctx.actor_type, actor_id=ctx.actor_id, actor_label=ctx.actor_label[:150],
        ip=ctx.ip, user_agent=ctx.user_agent, action=action,
        object_type=object_type, object_id=str(object_id), object_label=str(object_label)[:200],
        changes={k: _plain(v) for k, v in (changes or {}).items()},
    )
