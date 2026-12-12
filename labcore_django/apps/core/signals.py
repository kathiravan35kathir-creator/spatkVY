"""Automatic audit rows for create/update/delete on registered business models."""
from django.db.models.signals import post_delete, post_save, pre_save

from . import audit
from .models import AuditLog

SKIP_FIELDS = {"updated_at", "created_at", "password", "last_login", "token_hash"}
_registered: set = set()


def _snapshot(instance):
    return {f.attname: getattr(instance, f.attname) for f in instance._meta.concrete_fields if f.attname not in SKIP_FIELDS}


def _pre_save(sender, instance, **kwargs):
    if instance.pk and not instance._state.adding:
        old = sender._default_manager.filter(pk=instance.pk).first()
        instance._audit_before = _snapshot(old) if old else None
    else:
        instance._audit_before = None


def _post_save(sender, instance, created, **kwargs):
    after = _snapshot(instance)
    if created:
        audit.record(AuditLog.Action.CREATE, instance, changes={k: [None, v] for k, v in after.items() if v not in (None, "", [], {})})
        return
    before = getattr(instance, "_audit_before", None) or {}
    diff = {k: [before.get(k), v] for k, v in after.items() if before.get(k) != v}
    if diff:
        audit.record(AuditLog.Action.UPDATE, instance, changes=diff)


def _post_delete(sender, instance, **kwargs):
    audit.record(AuditLog.Action.DELETE, instance)


def register(*models):
    for model in models:
        if model in _registered:
            continue
        _registered.add(model)
        pre_save.connect(_pre_save, sender=model, dispatch_uid=f"audit-pre-{model._meta.label}")
        post_save.connect(_post_save, sender=model, dispatch_uid=f"audit-post-{model._meta.label}")
        post_delete.connect(_post_delete, sender=model, dispatch_uid=f"audit-del-{model._meta.label}")
