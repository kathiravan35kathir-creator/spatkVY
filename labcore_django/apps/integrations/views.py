"""Integrations screens and the payment-gateway webhook."""
import logging

from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.billing.models import Document

from . import services
from .models import EInvoice, EWayBill, PaymentLink
from .services import IntegrationError

log = logging.getLogger(__name__)


@permission_required("billing.view_document", raise_exception=True)
def index(request):
    links = PaymentLink.objects.select_related("document").order_by("-created_at")[:30]
    return render(request, "integrations/index.html", {"active_module": "integrations", "page_title": "Integrations", "status": services.status(),
                                                       "links": links, "irns": EInvoice.objects.select_related("document").order_by("-ack_date")[:20],
                                                       "ewbs": EWayBill.objects.select_related("document").order_by("-generated_at")[:20],
                                                       "email": _email_status()})


def _email_status():
    from django.conf import settings
    from apps.notify.providers.registry import is_live
    return {"ready": is_live("email") and settings.EMAIL_PROVIDER != "console", "host": settings.EMAIL_HOST,
            "account": settings.EMAIL_HOST_USER, "provider": settings.EMAIL_PROVIDER}


@require_POST
@permission_required("auth.change_user", raise_exception=True)
def test_email(request):
    """Owner: send one test email straight away, to check the email account in .env works."""
    from django.core.validators import validate_email
    from django.core.exceptions import ValidationError
    from apps.notify.providers.base import EmailMessageData
    from apps.notify.providers.registry import email as email_provider
    to = request.POST.get("to", "").strip()
    try:
        validate_email(to)
    except ValidationError:
        messages.error(request, "Enter the email address to send the test to.")
        return redirect("integrations:index")
    if not _email_status()["ready"]:
        messages.error(request, "Email is not set up yet: put the Gmail address and app password in .env, then restart the server.")
        return redirect("integrations:index")
    text = "This is a test email from SparkVy. If you can read it, customer emails will be delivered."
    result = email_provider().send(EmailMessageData(to, "SparkVy test email", f"<p>{text}</p>", text))
    if result.ok:
        messages.success(request, f"Test email sent to {to}. Check that inbox (and its spam folder).")
    else:
        messages.error(request, f"The test email was not sent: {result.error}")
    return redirect("integrations:index")


def _back(doc):
    return redirect("billing:doc", pk=doc.pk)


@require_POST
@permission_required("billing.add_payment", raise_exception=True)
def link_create(request, pk):
    doc = get_object_or_404(Document, pk=pk)
    try:
        link = services.create_payment_link(doc, user=request.user)
        messages.success(request, f"Payment link ready for ₹{link.amount}: {link.url}" + (" (TEST link: no real money)" if link.test else ""))
    except IntegrationError as error:
        messages.error(request, str(error))
    return _back(doc)


@require_POST
@permission_required("billing.add_payment", raise_exception=True)
def link_cancel(request, pk):
    link = get_object_or_404(PaymentLink, pk=pk)
    try:
        services.cancel_link(link, user=request.user)
        messages.success(request, "Payment link cancelled.")
    except IntegrationError as error:
        messages.error(request, str(error))
    return _back(link.document)


@permission_required("billing.add_payment", raise_exception=True)
def test_pay(request, ref):
    """Stand-in for a gateway's payment page, for TEST links only. Staff can mark the link paid to try the flow."""
    link = get_object_or_404(PaymentLink, provider_ref=ref, test=True)
    if request.method == "POST":
        try:
            services.mark_link_paid(link, gateway_payment_id=f"TEST-PAY-{link.provider_ref[-6:]}", user=request.user)
            messages.success(request, f"TEST payment of ₹{link.amount} recorded against {link.document.number}.")
        except IntegrationError as error:
            messages.error(request, str(error))
        return _back(link.document)
    return render(request, "integrations/test_pay.html", {"active_module": "integrations", "page_title": "Test payment", "link": link})


@require_POST
@permission_required("billing.issue_document", raise_exception=True)
def einvoice_create(request, pk):
    doc = get_object_or_404(Document, pk=pk)
    try:
        row = services.generate_einvoice(doc, user=request.user)
        messages.success(request, f"IRN generated: {row.irn}" + (" (TEST: not filed with the GST portal)" if row.test else ""))
    except IntegrationError as error:
        messages.error(request, str(error))
    return _back(doc)


@require_POST
@permission_required("billing.cancel_document", raise_exception=True)
def einvoice_cancel(request, pk):
    row = get_object_or_404(EInvoice, pk=pk)
    try:
        services.cancel_einvoice(row, request.POST.get("reason", ""), user=request.user)
        messages.success(request, "IRN cancelled.")
    except IntegrationError as error:
        messages.error(request, str(error))
    return _back(row.document)


@require_POST
@permission_required("billing.issue_document", raise_exception=True)
def eway_create(request, pk):
    doc = get_object_or_404(Document, pk=pk)
    try:
        distance = int(request.POST.get("distance_km") or 0)
        mode = request.POST.get("mode", EWayBill.Mode.ROAD)
        if mode not in EWayBill.Mode.values:
            raise IntegrationError("Choose how the goods travel.")
        row = services.generate_eway(doc, user=request.user, distance_km=distance, mode=mode, vehicle_no=request.POST.get("vehicle_no", "").strip(),
                                     transporter_id=request.POST.get("transporter_id", "").strip())
        messages.success(request, f"E-way bill {row.number} valid till {row.valid_until:%d/%m/%Y %H:%M}" + (" (TEST)" if row.test else ""))
    except (IntegrationError, ValueError) as error:
        messages.error(request, str(error) if isinstance(error, IntegrationError) else "Enter the distance as a number of km.")
    return _back(doc)


@require_POST
@permission_required("billing.cancel_document", raise_exception=True)
def eway_cancel(request, pk):
    row = get_object_or_404(EWayBill, pk=pk)
    try:
        services.cancel_eway(row, request.POST.get("reason", ""), user=request.user)
        messages.success(request, "E-way bill cancelled.")
    except IntegrationError as error:
        messages.error(request, str(error))
    return _back(row.document)


@csrf_exempt
@require_POST
def webhook(request, provider):
    """Payment gateway callback. No session; accepted only with a valid HMAC signature."""
    if provider not in ("razorpay", "cashfree"):
        raise Http404
    body = request.body[:200_000]
    try:
        services.handle_webhook(provider, body, request.headers)
    except IntegrationError as error:
        log.warning("Webhook from %s refused: %s", provider, error)
        return HttpResponseBadRequest("refused")
    except (ValueError, KeyError) as error:
        log.warning("Webhook from %s unreadable: %s", provider, error)
        return HttpResponseBadRequest("unreadable")
    return HttpResponse("ok")
