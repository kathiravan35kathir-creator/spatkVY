"""MSG91 SMS (India, DLT-registered templates via the Flow API)."""
from django.conf import settings

from .base import SendResult
from .http import post_json


class Msg91Sms:
    name = "msg91"

    def send(self, to, template_id, text, variables):
        if not settings.MSG91_AUTH_KEY or not template_id:
            return SendResult(ok=False, error="MSG91 is not configured for this template", retryable=False)
        payload = {"template_id": template_id, "short_url": "0", "recipients": [{"mobiles": to.lstrip("+"), **variables}]}
        status, body = post_json("https://control.msg91.com/api/v5/flow", payload, {"authkey": settings.MSG91_AUTH_KEY})
        if 200 <= status < 300 and isinstance(body, dict) and body.get("type") == "success":
            return SendResult(ok=True, provider_message_id=str(body.get("message", "")))
        return SendResult(ok=False, error=f"HTTP {status}: {body}"[:500], retryable=status == 0 or status >= 500)
