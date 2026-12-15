"""Sample data for the template preview on Settings → Templates. Nothing here is saved or sent."""
import datetime
from decimal import Decimal as D
from types import SimpleNamespace as NS

from django.template.loader import render_to_string
from django.utils import timezone

from . import doc_templates as dt
from .models import CompanyProfile


class _Rows(list):
    def all(self):
        return self


def _sample_document(kind):
    lines = _Rows([
        NS(description="X-ray diffraction (XRD), powder", sac_hsn="998346", qty=D("2"), unit="NOS", rate=D("1500"), discount_pct=D("10"),
           discount_amount=D("0"), taxable=D("2700"), gst_rate=D("18"), total=D("3186"), cgst=D("243"), sgst=D("243"), igst=D("0")),
        NS(description="Scanning electron microscopy (SEM) with EDS", sac_hsn="998346", qty=D("1"), unit="NOS", rate=D("2500"),
           discount_pct=D("0"), discount_amount=D("0"), taxable=D("2500"), gst_rate=D("18"), total=D("2950"), cgst=D("225"),
           sgst=D("225"), igst=D("0")),
    ])
    title = dt.KINDS[kind].title
    today = timezone.localdate()
    return NS(
        doc_type=kind, title=title, number="SVY/26-27/0042", status="issued", is_draft=False, date=today,
        due_date=today + datetime.timedelta(days=15) if kind == "invoice" else None,
        valid_until=today + datetime.timedelta(days=30) if kind == "quotation" else None,
        party_name="Example Materials Pvt Ltd", party_address="12 Industrial Estate\nCoimbatore 641021", party_gstin="33AAACE1234F1Z5",
        contact_name="R. Priya", contact_phone="9876543210", place_of_supply="33", customer_reference="PO-7781",
        sample_request=NS(request_no="REQ-2612-0007"), original_invoice=NS(number="SVY/26-27/0031", date=today) if kind == "credit_note" else None,
        reason="Rate revised" if kind == "credit_note" else "", reverse_charge=False, price_includes_tax=False, tax_applicable=True,
        is_interstate=False, subtotal=D("5500"), line_discount=D("300"), bill_discount=D("0"), taxable=D("5200"), cgst=D("468"),
        sgst=D("468"), igst=D("0"), round_off=D("0"), total=D("6136"), amount_paid=D("2000"), amount_credited=D("0"),
        balance_due=D("4136"), terms="Payment within 15 days.\nCheques in favour of the company.", notes="", lines=lines)


def _sample_payment():
    today = timezone.localdate()
    document = NS(get_doc_type_display=lambda: "Tax invoice", number="SVY/26-27/0042")
    return NS(number="RCP/26-27/0019", date=today, status="posted", customer=NS(party_name="Example Materials Pvt Ltd"),
              sample_request=NS(request_no="REQ-2612-0007"), get_mode_display=lambda: "UPI", reference="UTR 412345678901",
              cheque_no="", cheque_date=None, tds_amount=D("0"), amount=D("6136"), notes=""), \
        [NS(document=document, date=today, amount=D("6136"))]


def _sample_job():
    now = timezone.now()
    req = NS(customer_name="Example Materials Pvt Ltd", contact_name="R. Priya", institute="Example Materials Pvt Ltd",
             department="R&D", request_no="REQ-2612-0007", customer_reference="PO-7781", submitted_at=now)
    sample = NS(sample_code="SVY-2612-0003", material="Titanium dioxide powder", get_nature_display=lambda: "Powder", nature="powder",
                quantity="5 g", condition_on_receipt="Sealed, dry", received_at=now - datetime.timedelta(days=3), request=req)
    job = NS(job_code="SVY-2612-0003-XRD", test_name="X-ray diffraction (XRD)", sample=sample, started_at=now - datetime.timedelta(days=2),
             completed_at=now - datetime.timedelta(days=1), assigned_to=None, lab_notes="Anatase phase dominant; minor rutile peaks.")
    intake = [("Scan range (2θ)", "10–80", "°", "text"), ("Sample preparation", "As received", "", "select")]
    results = [("Major phase", "Anatase TiO₂", "", "text"), ("Crystallite size", "21.4", "nm", "number"),
               ("Rutile content", "6.2", "%", "number")]
    return job, intake, results


def render_preview(template) -> str:
    family = template.family
    if family == "billing":
        from apps.billing import pdf
        if template.kind == "receipt":
            payment, allocations = _sample_payment()
            return pdf.receipt_html(payment, allocations, template)
        return pdf.document_html(_sample_document(template.kind), "original", template)
    if family == "report":
        return _report_preview(template)
    if family == "label":
        return _label_preview(template)
    return _message_preview(template)


def _report_preview(template):
    from apps.billing.pdf import _file_data_uri, company_logo_uri
    t = template.values()
    company = CompanyProfile.get()
    job, intake, results = _sample_job()
    return render_to_string("lab/pdf/report.html", {
        "job": job, "sample": job.sample, "req": job.sample.request, "company": company, "t": t, "theme": template.design,
        "intake_rows": intake, "result_rows": results, "analyst": "A. Kumar",
        "logo": company_logo_uri(company) if t["show_logo"] else "", "signature": _file_data_uri(company.signature) if t["show_signature"] else "",
        "issued": timezone.localdate(), "page_size": t["page_size"]})


def _label_preview(template):
    from apps.intake.views import _qr_svg
    job, _i, _r = _sample_job()
    rows = [{"sample": job.sample, "qr": _qr_svg("https://example.invalid/lab/s/SVY-2612-0003/"), "tests": "XRD, SEM-EDS"}]
    return render_to_string("intake/labels.html", {"req": job.sample.request, "rows": rows, "t": template.values(), "preview": True,
                                                   "page_title": "Label preview"})


def _message_preview(template):
    from apps.notify.templates import render
    key = template.kind.removeprefix("msg_")
    samples = {
        "form_link": {"name": "R. Priya", "url": "https://portal.example/f/abc123", "expires": "14 Dec 2026 05:00 PM", "tests": "XRD, SEM-EDS"},
        "report_ready": {"name": "R. Priya", "sample_code": "SVY-2612-0003", "test": "X-ray diffraction (XRD)", "url": "https://portal.example/"},
        "document_share": {"name": "R. Priya", "doc_title": "Tax invoice", "number": "SVY/26-27/0042", "amount": "6,136.00",
                           "url": "https://portal.example/d/xyz789", "expires": "25 Dec 2026"},
        "payment_reminder": {"name": "R. Priya", "number": "SVY/26-27/0042", "amount": "6,136.00", "due_date": "05/12/2026", "days": 7,
                             "url": "https://rzp.io/i/example"},
    }[key]
    message = render(key, samples, template)
    return render_to_string("core/message_preview.html", {"m": message})
