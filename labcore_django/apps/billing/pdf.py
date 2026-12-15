"""Invoice / statement PDFs: Django HTML template → headless Chromium (Playwright).

The page is rendered with JavaScript disabled and every network request blocked, so the only
content is our own escaped template. Images (logo, signature, UPI QR) are inlined as data URIs.
"""
import base64
from functools import lru_cache
from pathlib import Path
import io
from urllib.parse import quote

import segno
from django.conf import settings
from django.template.loader import render_to_string

from apps.core.models import CompanyProfile
from apps.files.services import storage
from apps.gst.words import amount_in_words

COPIES = {"original": "Original for recipient", "duplicate": "Duplicate for transporter", "triplicate": "Triplicate for supplier"}


class PdfUnavailable(RuntimeError):
    pass


def _file_data_uri(stored):
    if not stored:
        return ""
    try:
        with storage().open(stored.storage_key, "rb") as handle:
            data = handle.read()
    except (OSError, ValueError):
        return ""
    return f"data:{stored.content_type};base64,{base64.b64encode(data).decode()}"


DEFAULT_LOGO = Path(settings.BASE_DIR) / "static" / "img" / "sparkvy-logo.jpeg"


@lru_cache(maxsize=1)
def _default_logo_uri() -> str:
    try:
        return "data:image/jpeg;base64," + base64.b64encode(DEFAULT_LOGO.read_bytes()).decode()
    except OSError:
        return ""


def company_logo_uri(company) -> str:
    """The logo uploaded in Settings → Company, else the SparkVy logo that ships with the app."""
    return _file_data_uri(company.logo) or _default_logo_uri()


def upi_qr(company, doc):
    """UPI intent QR (any UPI app). Amount = balance due, note = document number."""
    if not company.upi_id or doc.doc_type not in ("invoice", "proforma") or doc.status == "cancelled":
        return ""
    amount = doc.balance_due if doc.doc_type == "invoice" else doc.total
    if amount <= 0:
        return ""
    uri = (f"upi://pay?pa={quote(company.upi_id)}&pn={quote(company.legal_name[:50])}&am={amount:.2f}&cu=INR"
           f"&tn={quote(doc.number or '')}")
    buffer = io.BytesIO()
    segno.make(uri, error="m").save(buffer, kind="svg", scale=3, border=1)
    return "data:image/svg+xml;base64," + base64.b64encode(buffer.getvalue()).decode()


def rate_rows(doc):
    rows = {}
    for line in doc.lines.all():
        row = rows.setdefault(line.gst_rate, {"rate": line.gst_rate, "taxable": 0, "cgst": 0, "sgst": 0, "igst": 0})
        for key in ("taxable", "cgst", "sgst", "igst"):
            row[key] += getattr(line, key)
    return [rows[k] for k in sorted(rows)]


def _template(kind, template):
    from apps.core.models import DocumentTemplate
    return template if template is not None else DocumentTemplate.for_kind(kind)


def document_html(doc, copy="original", template=None) -> str:
    """The document as HTML, laid out by its template (Settings → Templates); the default one unless given."""
    company = CompanyProfile.get()
    template = _template(doc.doc_type, template)
    t = template.values()
    from apps.gst.states import name_of
    return render_to_string("billing/pdf/document.html", {
        "doc": doc, "lines": doc.lines.all(), "company": company, "theme": template.design, "t": t,
        "copy_label": COPIES.get(copy, ""), "rates": rate_rows(doc), "words": amount_in_words(doc.total),
        "logo": company_logo_uri(company) if t["show_logo"] else "",
        "signature": _file_data_uri(company.signature) if t["show_signature"] else "",
        "upi_qr": upi_qr(company, doc) if t["show_upi_qr"] else "",
        "pos_name": name_of(doc.place_of_supply), "company_state": name_of(company.state_code),
        "page_size": t["page_size"], "total_qty": sum((line.qty for line in doc.lines.all()), 0),
    })


def receipt_html(payment, allocations, template=None) -> str:
    company = CompanyProfile.get()
    template = _template("receipt", template)
    t = template.values()
    return render_to_string("billing/pdf/receipt.html", {
        "payment": payment, "allocations": allocations, "company": company, "theme": template.design, "t": t,
        "words": amount_in_words(payment.amount), "logo": company_logo_uri(company) if t["show_logo"] else "",
        "signature": _file_data_uri(company.signature) if t["show_signature"] else "", "page_size": t["page_size"],
    })


def html_to_pdf(html: str, page_size="A4") -> bytes:
    try:
        from playwright.sync_api import Error as PlaywrightError, sync_playwright
    except ImportError as error:  # pragma: no cover
        raise PdfUnavailable("Playwright is not installed. Run: pip install playwright && python -m playwright install chromium") from error
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--disable-gpu", "--no-first-run"])
            try:
                context = browser.new_context(java_script_enabled=False, offline=True)
                page = context.new_page()
                page.route("**/*", lambda route: route.abort() if not route.request.url.startswith("data:") else route.continue_())
                page.set_content(html, wait_until="load", timeout=getattr(settings, "PDF_TIMEOUT_MS", 15000))
                return page.pdf(format=page_size, print_background=True, prefer_css_page_size=True,
                                margin={"top": "0", "bottom": "0", "left": "0", "right": "0"})
            finally:
                browser.close()
    except PlaywrightError as error:
        raise PdfUnavailable(f"PDF engine failed: {error}. Is Chromium installed (python -m playwright install chromium)?") from error


def document_pdf(doc, copy="original", template=None) -> bytes:
    template = _template(doc.doc_type, template)
    return html_to_pdf(document_html(doc, copy, template), template.values()["page_size"])


def receipt_pdf(payment, template=None) -> bytes:
    template = _template("receipt", template)
    allocations = list(payment.allocations.select_related("document"))
    return html_to_pdf(receipt_html(payment, allocations, template), template.values()["page_size"])


def statement_pdf(context: dict) -> bytes:
    return html_to_pdf(render_to_string("billing/pdf/statement.html", context), "A4")
