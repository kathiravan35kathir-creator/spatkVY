from django.contrib.auth.decorators import permission_required
from django.http import FileResponse, Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404

from apps.core import audit
from apps.core.models import AuditLog

from . import services
from .models import StoredFile


@permission_required("files.view_storedfile", raise_exception=True)
def staff_download(request, pk):
    """Staff download: role-checked, then redirected to a 5-minute URL."""
    stored = get_object_or_404(StoredFile, pk=pk)
    audit.record(AuditLog.Action.FILE_DOWNLOAD, stored)
    return HttpResponseRedirect(services.signed_url(stored))


def signed_download(request, token):
    """Serves a local-storage file for a valid, unexpired signed token (S3 setups never hit this)."""
    stored = services.resolve_signed_token(token)
    if stored is None:
        raise Http404("This download link has expired. Open the page again to get a new link.")
    handle = services.storage().open(stored.storage_key, "rb")
    response = FileResponse(handle, as_attachment=True, filename=stored.original_name, content_type=stored.content_type)
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
