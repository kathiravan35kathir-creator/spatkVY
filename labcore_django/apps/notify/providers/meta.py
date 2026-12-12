"""WhatsApp Business Cloud API (Meta) template messages."""
from django.conf import settings

from .base import SendResult
from .http import post_json


class MetaCloudWhatsApp:
    name = "meta"

    def send_template(self, to, template, language, params):
        if not settings.META_WA_TOKEN or not settings.META_WA_PHONE_NUMBER_ID:
            return SendResult(ok=False, error="Meta WhatsApp is not configured", retryable=False)
        url = f"https://graph.facebook.com/{settings.META_WA_API_VERSION}/{settings.META_WA_PHONE_NUMBER_ID}/messages"
        payload = {
            "messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "template",
            "template": {"name": template, "language": {"code": language},
                         "components": [{"type": "body", "parameters": [{"type": "text", "text": str(p)} for p in params]}]},
        }
        status, body = post_json(url, payload, {"Authorization": f"Bearer {settings.META_WA_TOKEN}"})
        if 200 <= status < 300 and isinstance(body, dict) and body.get("messages"):
            return SendResult(ok=True, provider_message_id=body["messages"][0].get("id", ""))
        error = body.get("error", {}).get("message") if isinstance(body, dict) else str(body)
        return SendResult(ok=False, error=f"HTTP {status}: {error}"[:500], retryable=status == 0 or status >= 500 or status == 429)
