"""Errors as RFC 7807 problem+json: {type, title, status, detail, errors?}."""
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler


class Conflict(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The record was changed by someone else. Reload it and try again."
    default_code = "conflict"


def problem_handler(exc, context):
    if isinstance(exc, DjangoValidationError):
        exc = exceptions.ValidationError(detail=exc.message_dict if hasattr(exc, "error_dict") else {"detail": exc.messages})
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied(str(exc) or None)
    elif isinstance(exc, Http404):
        exc = exceptions.NotFound()
    response = exception_handler(exc, context)
    if response is None:
        return None
    data = response.data
    body = {"type": "about:blank", "title": getattr(exc, "default_code", "error").replace("_", " ").capitalize(),
            "status": response.status_code}
    if isinstance(exc, exceptions.ValidationError):
        body["title"] = "Please check the highlighted fields"
        flat = data if isinstance(data, dict) else {"detail": data}
        body["detail"] = "; ".join(str(v[0] if isinstance(v, list) and v else v) for v in flat.values())[:500]
        body["errors"] = flat
    else:
        body["detail"] = data.get("detail", "") if isinstance(data, dict) else str(data)
        if isinstance(data, dict) and "code" in data:
            body["code"] = data["code"]
        elif isinstance(data, dict) and getattr(data.get("detail"), "code", None) in ("pin_wrong", "pin_device_invalid"):
            body["code"] = data["detail"].code  # lets the desktop app tell a wrong PIN from a device that has to sign in again
    return Response(body, status=response.status_code, headers=getattr(response, "headers", None) and dict(response.headers),
                    content_type="application/problem+json")
