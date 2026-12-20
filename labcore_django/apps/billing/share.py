"""Send an issued document to the customer as a PDF link (WhatsApp / email).

The PDF is rendered once and stored privately (owned by the customer). The link carries a random
token; only its SHA-256 is stored. The portal serves the file when the token matches and has not
expired (RLS: app.share_token_hash), so a link can never reach another customer's documents.
"""
import datetime
import hashlib
import secrets

from django.conf import settings
from django.core.files.base import ContentFile
from django.utils import timezone

from apps.files.services import save_upload
from apps.notify import service as notify

from . import pdf
from .models import Document, Share

LINK_DAYS = 30


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def link_url(raw: str) -> str:
    return f"{settings.PORTAL_BASE_URL.rstrip('/')}/i/{raw}/"


def store_pdf(doc: Document, user=None):
    data = pdf.document_pdf(doc)
    name = f"{doc.get_doc_type_display()} {doc.number}.pdf".replace("/", "-")
    upload = ContentFile(data, name=name)
    upload.content_type = "application/pdf"
    return save_upload(upload, customer_id=doc.customer_id, user=user, via="system", allowed_ext=["pdf"], max_mb=20)


def share(doc: Document, *, channels, mobile="", email="", user=None) -> Share:
    if doc.is_draft or doc.status == Document.Status.CANCELLED:
        raise ValueError("Only issued documents can be sent.")
    raw = secrets.token_urlsafe(32)
    stored = store_pdf(doc, user)
    record = Share.objects.create(
        document=doc, customer_id=doc.customer_id, token_hash=hash_token(raw), pdf=stored, channel=",".join(channels),
        sent_to=", ".join(x for x in (mobile, email) if x)[:120], expires_at=timezone.now() + datetime.timedelta(days=LINK_DAYS),
        created_by=user,
    )
    notify.send("document_share", mobile=mobile, email=email, customer=doc.customer, related=doc, channels=channels, context={
        "name": doc.contact_name or doc.party_name, "doc_title": doc.title, "number": doc.number,
        "amount": f"{doc.total:,.2f}", "url": link_url(raw), "expires": timezone.localtime(record.expires_at).strftime("%d %b %Y"),
        "attachment_id": str(stored.pk),   # email also carries the PDF itself, so it opens without the portal link
    })
    return record
