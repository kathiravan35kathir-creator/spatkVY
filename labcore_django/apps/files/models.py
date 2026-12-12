import uuid

from django.conf import settings
from django.db import models


class StoredFile(models.Model):
    """A file in private storage. Never served directly: see services.signed_url()."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer = models.ForeignKey("parties.Party", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                 help_text="Owner customer; empty for company files")
    storage_key = models.CharField(max_length=255, unique=True)
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    uploaded_via = models.CharField(max_length=20, default="staff")  # staff | form_link | system
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.original_name
