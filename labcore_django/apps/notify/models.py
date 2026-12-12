import hashlib
import uuid

from django.db import models


class MessageLog(models.Model):
    """One outgoing message on one channel, with its delivery status."""
    class Channel(models.TextChoices):
        WHATSAPP = "whatsapp", "WhatsApp"
        SMS = "sms", "SMS"
        EMAIL = "email", "Email"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        SENT = "sent", "Sent"
        DELIVERED = "delivered", "Delivered"
        READ = "read", "Read"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer = models.ForeignKey("parties.Party", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    channel = models.CharField(max_length=10, choices=Channel.choices)
    provider = models.CharField(max_length=20, blank=True)
    template_key = models.CharField(max_length=40)
    to_address = models.CharField(max_length=200, help_text="Mobile in E.164 or email address")
    context = models.JSONField(default=dict, blank=True, help_text="Template variables")
    related_type = models.CharField(max_length=60, blank=True)
    related_id = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True)
    provider_message_id = models.CharField(max_length=128, blank=True, db_index=True)
    error = models.TextField(blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    fallback_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="fallbacks")
    queued_at = models.DateTimeField(auto_now_add=True, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-queued_at"]

    def __str__(self):
        return f"{self.get_channel_display()} {self.template_key} → {self.masked_to}"

    @property
    def masked_to(self):
        value = self.to_address
        if "@" in value:
            name, _, domain = value.partition("@")
            return f"{name[:2]}***@{domain}"
        return f"{value[:-4].rstrip()[:3]}*****{value[-4:]}" if len(value) > 6 else "****"

    @property
    def to_hash(self):
        return hashlib.sha256(self.to_address.encode()).hexdigest()[:16]
