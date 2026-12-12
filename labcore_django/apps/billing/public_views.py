"""Portal: a customer opens a shared invoice / quotation PDF at portal.<domain>/i/<token>/.

The token is the credential. The customer id comes from the share row the token resolves to
(read under RLS by token hash), never from the URL or the request body.
"""
from django.http import FileResponse, Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from apps.files.models import StoredFile
from apps.files.services import storage
from apps.intake.public_views import _rate_limited
from apps.portal import rls

from .models import Share
from .share import hash_token


@never_cache
def shared_document(request, token):
    if _rate_limited(request):
        return render(request, "intake/public/unavailable.html", {"reason": "Too many requests. Please wait a minute.", "page_title": "Please wait"}, status=429)
    if not token or len(token) > 100:
        raise Http404
    token_hash = hash_token(token)
    rls.set_share_token(token_hash)
    share = Share.objects.filter(token_hash=token_hash).first()
    if share is None:
        raise Http404("This link is not valid.")
    if share.expires_at < timezone.now():
        return render(request, "intake/public/unavailable.html", {
            "reason": "This link has expired. Please ask the lab to send the document again.", "page_title": "Link expired"}, status=410)
    rls.set_customer(share.customer_id)
    stored = StoredFile.objects.filter(pk=share.pdf_id).first()
    if stored is None:
        raise Http404
    if share.opened_at is None:
        Share.objects.filter(pk=share.pk).update(opened_at=timezone.now(), updated_at=timezone.now())
    response = FileResponse(storage().open(stored.storage_key, "rb"), as_attachment=False, filename=stored.original_name, content_type="application/pdf")
    response["Cache-Control"] = "private, no-store"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
