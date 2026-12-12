"""Private file storage: validated upload, ownership-checked download through short-lived URLs."""
import hashlib
import os
import uuid

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.files.storage import storages
from django.urls import reverse
from django.utils import timezone

from .models import StoredFile

ALLOWED = {
    ".pdf": ("application/pdf", [b"%PDF-"]),
    ".png": ("image/png", [b"\x89PNG\r\n\x1a\n"]),
    ".jpg": ("image/jpeg", [b"\xff\xd8\xff"]),
    ".jpeg": ("image/jpeg", [b"\xff\xd8\xff"]),
    ".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", [b"PK\x03\x04"]),
    ".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", [b"PK\x03\x04"]),
    ".xls": ("application/vnd.ms-excel", [b"\xd0\xcf\x11\xe0"]),
    ".doc": ("application/msword", [b"\xd0\xcf\x11\xe0"]),
    ".csv": ("text/csv", []),
    ".txt": ("text/plain", []),
    ".zip": ("application/zip", [b"PK"]),
}
SIGNING_SALT = "svy.files.download"


def storage():
    return storages["private"]


def validate_upload(upload, allowed_ext=None, max_mb=None):
    """Check extension, size and the file's leading bytes (not just its claimed type)."""
    ext = os.path.splitext(upload.name)[1].lower()
    allowed = [e.lower() if e.startswith(".") else "." + e.lower() for e in (allowed_ext or ALLOWED.keys())]
    if ext not in ALLOWED or ext not in allowed:
        raise ValidationError(f"File type {ext or '(none)'} is not allowed. Allowed: {', '.join(sorted(allowed))}")
    limit = (max_mb or settings.MAX_UPLOAD_MB) * 1024 * 1024
    if upload.size > limit:
        raise ValidationError(f"File is larger than {limit // (1024 * 1024)} MB.")
    if upload.size == 0:
        raise ValidationError("File is empty.")
    signatures = ALLOWED[ext][1]
    if signatures:
        head = upload.read(8)
        upload.seek(0)
        if not any(head.startswith(sig) for sig in signatures):
            raise ValidationError("File content does not match its type.")
    return ext


def save_upload(upload, *, customer_id=None, user=None, via="staff", allowed_ext=None, max_mb=None) -> StoredFile:
    ext = validate_upload(upload, allowed_ext, max_mb)
    digest = hashlib.sha256()
    for chunk in upload.chunks():
        digest.update(chunk)
    upload.seek(0)
    now = timezone.now()
    key = f"{now:%Y/%m}/{uuid.uuid4().hex}{ext}"
    stored_key = storage().save(key, upload)
    return StoredFile.objects.create(
        customer_id=customer_id, storage_key=stored_key, original_name=os.path.basename(upload.name)[:255],
        content_type=ALLOWED[ext][0], size=upload.size, sha256=digest.hexdigest(),
        uploaded_by=user if user and user.is_authenticated else None, uploaded_via=via,
    )


def signed_url(stored: StoredFile, base_url: str = "") -> str:
    """Short-lived URL for a file the caller has ALREADY authorised the requester to read.

    S3-compatible storage returns a presigned URL; local storage gets a signed app URL.
    Both expire after SIGNED_URL_TTL_SECONDS.
    """
    backend = storage()
    if backend.__class__.__module__.startswith("storages."):
        return backend.url(stored.storage_key, parameters={
            "ResponseContentDisposition": f'attachment; filename="{stored.original_name}"',
        }, expire=settings.SIGNED_URL_TTL_SECONDS)
    token = signing.dumps({"f": str(stored.pk)}, salt=SIGNING_SALT)
    return f"{base_url}{reverse('files:signed', kwargs={'token': token})}"


def resolve_signed_token(token: str) -> StoredFile | None:
    try:
        data = signing.loads(token, salt=SIGNING_SALT, max_age=settings.SIGNED_URL_TTL_SECONDS)
    except signing.BadSignature:  # includes SignatureExpired
        return None
    return StoredFile.objects.filter(pk=data.get("f")).first()
