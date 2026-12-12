"""Payment links, e-invoice and e-way bill. The only code that talks to the providers in providers.py."""
import datetime
import re
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.billing import services as billing
from apps.billing.models import Document
from apps.core import audit
from apps.core.models import AuditLog, CompanyProfile
from apps.ledger.models import Account

from . import providers
from .models import EInvoice, EWayBill, PaymentLink

ZERO = Decimal("0.00")
T, S = Document.Type, Document.Status
UNITS = {"nos": "NOS", "unit": "UNT", "kg": "KGS", "g": "GMS", "l": "LTR", "ml": "MLT", "box": "BOX", "test": "OTH", "service": "OTH"}


class IntegrationError(ValueError):
    pass


def _wrap(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except providers.ProviderError as error:
        raise IntegrationError(str(error)) from error


# --------------------------------------------------------------------------- payment links

def _online_account():
    account = Account.objects.filter(kind=Account.Kind.BANK, is_active=True, is_deleted=False).order_by("code").first()
    if account is None:
        raise IntegrationError("Add a bank account under Cash & bank first; online payments are received there.")
    return account


@transaction.atomic
def create_payment_link(doc: Document, *, user) -> PaymentLink:
    doc = Document.objects.select_for_update().get(pk=doc.pk)
    if doc.doc_type != T.INVOICE or doc.status not in (S.ISSUED, S.PARTLY_PAID):
        raise IntegrationError("Payment links are for issued invoices that still have money due.")
    if doc.balance_due <= 0:
        raise IntegrationError("Nothing is due on this invoice.")
    open_link = doc.payment_links.filter(status=PaymentLink.Status.CREATED, amount=doc.balance_due).first()
    if open_link:
        return open_link
    provider = providers.payments()
    customer = doc.customer
    result = _wrap(provider.create_link, doc, doc.balance_due, customer_phone=customer.phone_number or "", customer_email=customer.email or "")
    link = PaymentLink.objects.create(document=doc, amount=doc.balance_due, provider=provider.name, provider_ref=result.ref, url=result.url,
                                      test=result.test, expires_at=result.expires_at, created_by=user, updated_by=user)
    audit.record(AuditLog.Action.CREATE, link, changes={"invoice": doc.number, "amount": doc.balance_due, "provider": provider.name})
    return link


@transaction.atomic
def mark_link_paid(link: PaymentLink, *, gateway_payment_id="", amount=None, user=None):
    """Record the receipt for a paid link. Safe to call twice (webhooks retry)."""
    link = PaymentLink.objects.select_for_update().get(pk=link.pk)
    if link.status == PaymentLink.Status.PAID:
        return link
    if link.status != PaymentLink.Status.CREATED:
        raise IntegrationError("This link is no longer open.")
    doc = link.document
    paid = Decimal(amount) if amount is not None else link.amount
    allocate = min(paid, doc.balance_due) if doc.status in (S.ISSUED, S.PARTLY_PAID) else ZERO
    payment = billing.record_payment(doc.customer, date=timezone.localdate(), mode="upi", account=_online_account(), amount=paid,
                                     reference=(gateway_payment_id or link.provider_ref)[:60],
                                     allocations=[(doc, allocate)] if allocate > 0 else [], user=user or link.created_by,
                                     notes=f"Paid online through {link.provider} link {link.provider_ref}{' (TEST)' if link.test else ''}")
    link.status, link.paid_at, link.gateway_payment_id, link.payment = PaymentLink.Status.PAID, timezone.now(), gateway_payment_id[:80], payment
    link.save()
    return link


@transaction.atomic
def cancel_link(link: PaymentLink, *, user):
    if link.status != PaymentLink.Status.CREATED:
        raise IntegrationError("Only an open link can be cancelled.")
    _wrap(providers.payments(link.provider).cancel_link, link.provider_ref)
    link.status, link.updated_by = PaymentLink.Status.CANCELLED, user
    link.save()
    return link


def handle_webhook(provider_name, body: bytes, headers):
    """Verify the signature, then mark the link paid. Returns the link, or None for events we ignore."""
    provider = providers.payments(provider_name)
    if not provider.verify_webhook(body, headers):
        raise IntegrationError("Signature check failed.")
    event = provider.parse_webhook(body)
    if event is None or not event.paid:
        return None
    link = PaymentLink.objects.filter(provider=provider.name, provider_ref=event.ref).first()
    if link is None:
        raise IntegrationError("Unknown payment link.")
    return mark_link_paid(link, gateway_payment_id=event.gateway_payment_id, amount=event.amount or None)


# --------------------------------------------------------------------------- e-invoice (schema INV-01 v1.1)

def _addr(text):
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    pin = next((m.group(0) for m in (re.search(r"\b[1-9]\d{5}\b", l) for l in reversed(lines)) if m), "")
    return (lines[0] if lines else "")[:100], (lines[1] if len(lines) > 1 else "")[:100], (lines[-1] if lines else "")[:50], pin


def _n(value):
    return float(Decimal(value).quantize(Decimal("0.01")))


def einvoice_payload(doc: Document) -> dict:
    company = CompanyProfile.get()
    if not company.gstin:
        raise IntegrationError("Enter the company GSTIN under Settings → Company first.")
    if doc.doc_type not in (T.INVOICE, T.CREDIT_NOTE) or doc.is_draft or doc.status == S.CANCELLED:
        raise IntegrationError("E-invoices are for issued tax invoices and credit notes.")
    if not doc.party_gstin:
        raise IntegrationError("E-invoicing is for registered buyers (B2B). This customer has no GSTIN.")
    s1, s2, sloc, spin = _addr(company.address)
    b1, b2, bloc, bpin = _addr(doc.party_address)
    party = doc.customer
    items = []
    for i, line in enumerate(doc.lines.all(), start=1):
        gross = line.qty * line.rate
        items.append({"SlNo": str(i), "PrdDesc": line.description[:300], "IsServc": "Y" if (line.sac_hsn or "").startswith("99") else "N",
                      "HsnCd": line.sac_hsn or "", "Qty": float(line.qty), "Unit": UNITS.get(line.unit, "OTH"), "UnitPrice": _n(line.rate),
                      "TotAmt": _n(gross), "Discount": _n(gross - line.taxable), "AssAmt": _n(line.taxable), "GstRt": float(line.gst_rate),
                      "IgstAmt": _n(line.igst), "CgstAmt": _n(line.cgst), "SgstAmt": _n(line.sgst), "TotItemVal": _n(line.total)})
    return {
        "Version": "1.1",
        "TranDtls": {"TaxSch": "GST", "SupTyp": "B2B", "RegRev": "Y" if doc.reverse_charge else "N", "IgstOnIntra": "N"},
        "DocDtls": {"Typ": "CRN" if doc.doc_type == T.CREDIT_NOTE else "INV", "No": doc.number, "Dt": doc.date.strftime("%d/%m/%Y")},
        "SellerDtls": {"Gstin": company.gstin, "LglNm": company.legal_name, "Addr1": s1 or company.legal_name, "Addr2": s2, "Loc": sloc or "-",
                       "Pin": int(spin) if spin else None, "Stcd": doc.supplier_state},
        "BuyerDtls": {"Gstin": doc.party_gstin, "LglNm": doc.party_name, "Pos": doc.place_of_supply, "Addr1": b1 or doc.party_name, "Addr2": b2,
                      "Loc": party.billing_city or bloc or "-", "Pin": int(party.billing_pincode or bpin) if (party.billing_pincode or bpin) else None,
                      "Stcd": doc.party_state or doc.place_of_supply},
        "ItemList": items,
        "ValDtls": {"AssVal": _n(doc.taxable), "CgstVal": _n(doc.cgst), "SgstVal": _n(doc.sgst), "IgstVal": _n(doc.igst),
                    "RndOffAmt": _n(doc.round_off), "TotInvVal": _n(doc.total)},
    }


@transaction.atomic
def generate_einvoice(doc: Document, *, user) -> EInvoice:
    doc = Document.objects.select_for_update().get(pk=doc.pk)
    existing = EInvoice.objects.filter(document=doc).first()
    if existing and existing.status == EInvoice.Status.ACTIVE:
        raise IntegrationError("This document already has an IRN.")
    if existing:
        raise IntegrationError("The IRN for this document was cancelled. An IRN cannot be made again for the same number.")
    payload = einvoice_payload(doc)
    provider = providers.einvoice()
    result = _wrap(provider.generate_irn, payload)
    row = EInvoice.objects.create(document=doc, irn=result.irn, ack_no=result.ack_no, ack_date=result.ack_date, signed_qr=result.signed_qr,
                                  provider=provider.name, test=result.test, payload=payload, created_by=user, updated_by=user)
    audit.record(AuditLog.Action.CREATE, row, changes={"irn": row.irn, "document": doc.number, "test": row.test})
    return row


@transaction.atomic
def cancel_einvoice(row: EInvoice, reason: str, *, user) -> EInvoice:
    if row.status != EInvoice.Status.ACTIVE:
        raise IntegrationError("Already cancelled.")
    if timezone.now() - row.ack_date > datetime.timedelta(hours=24):
        raise IntegrationError("An IRN can only be cancelled within 24 hours. Issue a credit note instead.")
    if not reason.strip():
        raise IntegrationError("Give a reason.")
    _wrap(providers.einvoice(row.provider).cancel_irn, row.irn, reason)
    row.status, row.cancelled_at, row.cancel_reason, row.updated_by = EInvoice.Status.CANCELLED, timezone.now(), reason[:200], user
    row.save()
    return row


# --------------------------------------------------------------------------- e-way bill

def eway_payload(doc: Document, *, distance_km, mode, vehicle_no, transporter_id) -> dict:
    payload = einvoice_payload(doc) if doc.party_gstin else {}
    return {"Irn": getattr(getattr(doc, "einvoice", None), "irn", ""), "Distance": int(distance_km), "TransMode": mode,
            "TransId": transporter_id, "VehNo": vehicle_no.replace(" ", "").upper(), "VehType": "R", "DocNo": doc.number,
            "DocDt": doc.date.strftime("%d/%m/%Y"), "TotInvVal": _n(doc.total), "Items": payload.get("ItemList", [])}


@transaction.atomic
def generate_eway(doc: Document, *, user, distance_km, mode=EWayBill.Mode.ROAD, vehicle_no="", transporter_id="") -> EWayBill:
    if doc.doc_type not in (T.INVOICE, T.DELIVERY_CHALLAN) or doc.is_draft or doc.status == S.CANCELLED:
        raise IntegrationError("E-way bills are for issued invoices and delivery challans.")
    if not vehicle_no and not transporter_id:
        raise IntegrationError("Enter the vehicle number or the transporter's ID.")
    if not 0 < int(distance_km) <= 4000:
        raise IntegrationError("Enter the distance in km (1 to 4000).")
    if doc.eway_bills.filter(status=EWayBill.Status.ACTIVE).exists():
        raise IntegrationError("This document already has an active e-way bill.")
    provider = providers.einvoice()
    result = _wrap(provider.generate_ewb, eway_payload(doc, distance_km=distance_km, mode=mode, vehicle_no=vehicle_no, transporter_id=transporter_id))
    row = EWayBill.objects.create(document=doc, number=result.number, generated_at=result.generated_at, valid_until=result.valid_until, mode=mode,
                                  vehicle_no=vehicle_no.upper()[:15], transporter_id=transporter_id.upper()[:15], distance_km=int(distance_km),
                                  provider=provider.name, test=result.test, created_by=user, updated_by=user)
    audit.record(AuditLog.Action.CREATE, row, changes={"ewb": row.number, "document": doc.number, "test": row.test})
    return row


@transaction.atomic
def cancel_eway(row: EWayBill, reason: str, *, user) -> EWayBill:
    if row.status != EWayBill.Status.ACTIVE:
        raise IntegrationError("Already cancelled.")
    if not reason.strip():
        raise IntegrationError("Give a reason.")
    _wrap(providers.einvoice(row.provider).cancel_ewb, row.number, reason)
    row.status, row.cancel_reason, row.updated_by = EWayBill.Status.CANCELLED, reason[:200], user
    row.save()
    return row


def status():
    """What each integration is set to, for the settings page. Never shows key values."""
    from django.conf import settings
    def has(*names):
        return all(bool(getattr(settings, n, "")) for n in names)
    return [
        {"name": "Payment links", "provider": settings.PAYMENT_PROVIDER, "test": settings.PAYMENT_PROVIDER == "test",
         "ready": {"test": True, "razorpay": has("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET"), "cashfree": has("CASHFREE_APP_ID", "CASHFREE_SECRET_KEY")}
         .get(settings.PAYMENT_PROVIDER, False),
         "webhook": has("RAZORPAY_WEBHOOK_SECRET") if settings.PAYMENT_PROVIDER == "razorpay" else None},
        {"name": "E-invoice and e-way bill", "provider": settings.EINVOICE_PROVIDER, "test": settings.EINVOICE_PROVIDER == "test",
         "ready": settings.EINVOICE_PROVIDER == "test" or has("GSP_BASE_URL", "GSP_CLIENT_ID", "GSP_CLIENT_SECRET", "GSP_USERNAME", "GSP_PASSWORD")},
        {"name": "WhatsApp", "provider": settings.WHATSAPP_PROVIDER, "test": settings.WHATSAPP_PROVIDER == "console",
         "ready": settings.WHATSAPP_PROVIDER == "console" or has("META_WA_TOKEN", "META_WA_PHONE_NUMBER_ID")},
        {"name": "SMS", "provider": settings.SMS_PROVIDER, "test": settings.SMS_PROVIDER == "console",
         "ready": settings.SMS_PROVIDER == "console" or has("MSG91_AUTH_KEY")},
    ]
