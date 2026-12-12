"""Provider interfaces for payment links and GST e-invoice / e-way bill.

The default provider for each is `test`: it makes no network call and returns numbers that start with TEST-.
Real providers are picked with environment variables (PAYMENT_PROVIDER, EINVOICE_PROVIDER) and use keys from the
environment only. They are written to the providers' published APIs, and must be tried in the provider's sandbox
before switching on.
"""
import base64
import hashlib
import hmac
import json
import secrets
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.urls import reverse
from django.utils import timezone


class ProviderError(Exception):
    pass


def _http(method, url, *, body=None, headers=None, auth=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    if auth:
        token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
        request.add_header("Authorization", f"Basic {token}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https endpoints from settings
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:300]
        raise ProviderError(f"The provider refused the request ({error.code}): {detail}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise ProviderError(f"Could not reach the provider: {error}") from error


# --------------------------------------------------------------------------- payment links

@dataclass
class LinkResult:
    ref: str
    url: str
    expires_at: datetime | None = None
    test: bool = False


@dataclass
class WebhookEvent:
    ref: str
    paid: bool
    gateway_payment_id: str = ""
    amount: Decimal | None = None


class TestPayments:
    name = "test"

    def create_link(self, doc, amount, *, customer_phone="", customer_email="") -> LinkResult:
        ref = f"TEST-PL-{secrets.token_hex(6).upper()}"
        url = settings.ADMIN_BASE_URL + reverse("integrations:test_pay", args=[ref])
        return LinkResult(ref, url, timezone.now() + timedelta(days=7), test=True)

    def cancel_link(self, ref):
        return True

    def verify_webhook(self, body: bytes, headers) -> bool:
        return False  # the test provider never takes webhooks; its page records the payment directly

    def parse_webhook(self, body: bytes):
        return None


class Razorpay:
    """Razorpay Payment Links API: https://razorpay.com/docs/api/payments/payment-links/"""
    name = "razorpay"
    base = "https://api.razorpay.com/v1"

    def _auth(self):
        if not (settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET):
            raise ProviderError("Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in .env first.")
        return settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET

    def create_link(self, doc, amount, *, customer_phone="", customer_email="") -> LinkResult:
        expire = timezone.now() + timedelta(days=15)
        body = {"amount": int(Decimal(amount) * 100), "currency": "INR", "accept_partial": False, "reference_id": doc.number,
                "description": f"Invoice {doc.number}", "expire_by": int(expire.timestamp()),
                "customer": {"name": doc.party_name[:50], "contact": customer_phone, "email": customer_email},
                "notify": {"sms": False, "email": False}, "reminder_enable": False, "notes": {"document": str(doc.pk)}}
        data = _http("POST", f"{self.base}/payment_links", body=body, auth=self._auth())
        return LinkResult(data["id"], data["short_url"], expire)

    def cancel_link(self, ref):
        _http("POST", f"{self.base}/payment_links/{ref}/cancel", auth=self._auth())
        return True

    def verify_webhook(self, body: bytes, headers) -> bool:
        secret = settings.RAZORPAY_WEBHOOK_SECRET
        given = headers.get("X-Razorpay-Signature", "")
        if not secret or not given:
            return False
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, given)

    def parse_webhook(self, body: bytes):
        data = json.loads(body)
        if data.get("event") != "payment_link.paid":
            return None
        link = data["payload"]["payment_link"]["entity"]
        payment = data["payload"].get("payment", {}).get("entity", {})
        return WebhookEvent(link["id"], True, payment.get("id", ""), Decimal(link.get("amount_paid", 0)) / 100)


class Cashfree:
    """Cashfree Payment Links API (2023-08-01): https://docs.cashfree.com/reference/pgcreatelink"""
    name = "cashfree"
    version = "2023-08-01"

    @property
    def base(self):
        return "https://sandbox.cashfree.com/pg" if settings.CASHFREE_SANDBOX else "https://api.cashfree.com/pg"

    def _headers(self):
        if not (settings.CASHFREE_APP_ID and settings.CASHFREE_SECRET_KEY):
            raise ProviderError("Set CASHFREE_APP_ID and CASHFREE_SECRET_KEY in .env first.")
        return {"x-client-id": settings.CASHFREE_APP_ID, "x-client-secret": settings.CASHFREE_SECRET_KEY, "x-api-version": self.version}

    def create_link(self, doc, amount, *, customer_phone="", customer_email="") -> LinkResult:
        ref = f"{(doc.number or 'DOC').replace('/', '-')}-{secrets.token_hex(3)}"
        expire = timezone.now() + timedelta(days=15)
        body = {"link_id": ref, "link_amount": float(amount), "link_currency": "INR", "link_purpose": f"Invoice {doc.number}",
                "customer_details": {"customer_name": doc.party_name[:50], "customer_phone": customer_phone, "customer_email": customer_email},
                "link_expiry_time": expire.isoformat(), "link_notify": {"send_sms": False, "send_email": False},
                "link_notes": {"document": str(doc.pk)}}
        data = _http("POST", f"{self.base}/links", body=body, headers=self._headers())
        return LinkResult(data.get("link_id", ref), data["link_url"], expire)

    def cancel_link(self, ref):
        _http("POST", f"{self.base}/links/{ref}/cancel", headers=self._headers())
        return True

    def verify_webhook(self, body: bytes, headers) -> bool:
        secret = settings.CASHFREE_SECRET_KEY
        given, stamp = headers.get("x-webhook-signature", ""), headers.get("x-webhook-timestamp", "")
        if not secret or not given or not stamp:
            return False
        expected = base64.b64encode(hmac.new(secret.encode(), stamp.encode() + body, hashlib.sha256).digest()).decode()
        return hmac.compare_digest(expected, given)

    def parse_webhook(self, body: bytes):
        data = json.loads(body).get("data", {})
        link = data.get("link") or {}
        order = data.get("order") or {}
        if (link.get("link_status") or "").upper() != "PAID":
            return None
        return WebhookEvent(link.get("link_id", ""), True, str(order.get("transaction_id") or order.get("order_id") or ""),
                            Decimal(str(link.get("link_amount_paid") or 0)))


PAYMENT_PROVIDERS = {"test": TestPayments, "razorpay": Razorpay, "cashfree": Cashfree}


def payments(name=None):
    name = (name or settings.PAYMENT_PROVIDER or "test").lower()
    if name not in PAYMENT_PROVIDERS:
        raise ProviderError(f"Unknown PAYMENT_PROVIDER “{name}”.")
    return PAYMENT_PROVIDERS[name]()


# --------------------------------------------------------------------------- e-invoice / e-way bill

@dataclass
class IrnResult:
    irn: str
    ack_no: str
    ack_date: datetime
    signed_qr: str
    test: bool = False


@dataclass
class EwbResult:
    number: str
    generated_at: datetime
    valid_until: datetime | None
    test: bool = False
    extra: dict = field(default_factory=dict)


def ewb_validity(generated_at, distance_km):
    """Validity rule for ordinary cargo: 1 day per 200 km (or part), ending at midnight of the last day."""
    days = max(1, -(-int(distance_km or 0) // 200))
    end = timezone.localtime(generated_at) + timedelta(days=days)
    return end.replace(hour=23, minute=59, second=59, microsecond=0)


class TestEInvoice:
    name = "test"

    def generate_irn(self, payload) -> IrnResult:
        seller, doc = payload["SellerDtls"]["Gstin"], payload["DocDtls"]
        digest = hashlib.sha256(f"{seller}{doc['No']}{doc['Typ']}{doc['Dt']}".encode()).hexdigest()
        now = timezone.now()
        qr = json.dumps({"SellerGstin": seller, "BuyerGstin": payload["BuyerDtls"]["Gstin"], "DocNo": doc["No"], "DocTyp": doc["Typ"],
                         "DocDt": doc["Dt"], "TotInvVal": payload["ValDtls"]["TotInvVal"], "Irn": f"TEST-{digest[:59]}", "TEST": True})
        return IrnResult(f"TEST-{digest[:59]}", f"TEST{now:%y%m%d%H%M%S}", now, qr, test=True)

    def cancel_irn(self, irn, reason):
        return True

    def generate_ewb(self, payload) -> EwbResult:
        now = timezone.now()
        return EwbResult(f"TEST-{secrets.randbelow(10**10):010d}", now, ewb_validity(now, payload.get("Distance", 0)), test=True)

    def cancel_ewb(self, number, reason):
        return True


class Gsp:
    """A GST Suvidha Provider that exposes the NIC e-invoice API as JSON over HTTPS. Set GSP_BASE_URL and the
    credentials your GSP gives you. Paths follow the NIC API; check them against your GSP's documentation."""
    name = "gsp"

    def _headers(self):
        needed = ["GSP_BASE_URL", "GSP_CLIENT_ID", "GSP_CLIENT_SECRET", "GSP_USERNAME", "GSP_PASSWORD"]
        missing = [k for k in needed if not getattr(settings, k)]
        if missing:
            raise ProviderError(f"Set {', '.join(missing)} in .env first.")
        return {"client_id": settings.GSP_CLIENT_ID, "client_secret": settings.GSP_CLIENT_SECRET, "user_name": settings.GSP_USERNAME,
                "password": settings.GSP_PASSWORD, "gstin": settings.GSP_GSTIN}

    def generate_irn(self, payload) -> IrnResult:
        data = _http("POST", f"{settings.GSP_BASE_URL.rstrip('/')}/eicore/v1.03/Invoice", body=payload, headers=self._headers())
        result = data.get("Data") or data
        return IrnResult(result["Irn"], str(result["AckNo"]), datetime.fromisoformat(str(result["AckDt"])), result.get("SignedQRCode", ""))

    def cancel_irn(self, irn, reason):
        _http("POST", f"{settings.GSP_BASE_URL.rstrip('/')}/eicore/v1.03/Invoice/Cancel", body={"Irn": irn, "CnlRsn": "2", "CnlRem": reason[:100]},
              headers=self._headers())
        return True

    def generate_ewb(self, payload) -> EwbResult:
        data = _http("POST", f"{settings.GSP_BASE_URL.rstrip('/')}/eiewb/v1.03/ewaybill", body=payload, headers=self._headers())
        result = data.get("Data") or data
        valid = result.get("EwbValidTill")
        return EwbResult(str(result["EwbNo"]), timezone.now(), datetime.fromisoformat(valid) if valid else None)

    def cancel_ewb(self, number, reason):
        _http("POST", f"{settings.GSP_BASE_URL.rstrip('/')}/ewaybillapi/v1.03/ewayapi", body={"action": "CANEWB", "ewbNo": number,
              "cancelRsnCode": 2, "cancelRmrk": reason[:50]}, headers=self._headers())
        return True


EINVOICE_PROVIDERS = {"test": TestEInvoice, "gsp": Gsp}


def einvoice(name=None):
    name = (name or settings.EINVOICE_PROVIDER or "test").lower()
    if name not in EINVOICE_PROVIDERS:
        raise ProviderError(f"Unknown EINVOICE_PROVIDER “{name}”.")
    return EINVOICE_PROVIDERS[name]()
