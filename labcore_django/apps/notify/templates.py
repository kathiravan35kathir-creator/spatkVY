"""Message templates. WhatsApp templates must be approved in the provider's console with the
same parameter order; SMS templates must be DLT-registered (template id via env)."""
from dataclasses import dataclass

from django.template.loader import render_to_string

from apps.core.models import CompanyProfile
from django.conf import settings


@dataclass(frozen=True)
class Template:
    key: str
    whatsapp_name: str
    whatsapp_params: tuple[str, ...]
    sms_text: str
    email_subject: str
    email_template: str


TEMPLATES = {
    "form_link": Template(
        "form_link", "sample_form_link", ("name", "company", "url", "expires"),
        "Dear {name}, please fill your sample test request for {company}: {url} (valid till {expires})",
        "Sample analysis request form from {company}", "notify/email/form_link.html"),
    "report_ready": Template(
        "report_ready", "test_report_ready", ("name", "sample_code", "test", "url"),
        "Dear {name}, the {test} report for sample {sample_code} is ready. View it at {url}",
        "Test report ready: {sample_code}", "notify/email/report_ready.html"),
    "document_share": Template(
        "document_share", "billing_document", ("name", "doc_title", "number", "amount", "url"),
        "Dear {name}, your {doc_title} {number} for Rs {amount} from {company}: {url}",
        "{doc_title} {number} from {company}", "notify/email/document_share.html"),
    "payment_reminder": Template(
        "payment_reminder", "payment_reminder", ("name", "number", "amount", "due_date", "url"),
        "Dear {name}, invoice {number} for Rs {amount} from {company} was due on {due_date}. {url}",
        "Payment reminder: invoice {number}", "notify/email/custom.html"),
}


def env_override(kind: str, key: str, default: str) -> str:
    return getattr(settings, f"{kind}_{key.upper()}", None) or default


def render(key: str, context: dict, template=None) -> dict:
    """The message in every channel. Wording comes from the default "Customer messages" template for this key
    (Settings → Templates), with {placeholders} filled from the context. WhatsApp keeps its approved parameter order."""
    from apps.core import doc_templates as dt
    from apps.core.models import DocumentTemplate
    spec = TEMPLATES[key]
    company = CompanyProfile.get()
    ctx = {"company": company.legal_name, **context}
    if key == "form_link" and not ctx.get("tests"):
        ctx["tests"] = "your samples"
    kind = f"msg_{key}"
    chosen = template if template is not None else DocumentTemplate.for_kind(kind)
    words = chosen.values()
    allowed = dt.KINDS[kind].placeholders
    body = dt.fill(words["email_body"], ctx, allowed)
    return {
        "whatsapp_name": words["whatsapp_name"] or env_override("WA_TEMPLATE", key, spec.whatsapp_name),
        "whatsapp_params": [str(ctx.get(p, "")) for p in spec.whatsapp_params],
        "sms_text": dt.fill(words["sms_text"], ctx, allowed),
        "sms_template_id": env_override("MSG91_TEMPLATE", key, ""),
        "email_subject": " ".join(dt.fill(words["email_subject"], ctx, allowed).split()),
        "email_html": render_to_string("notify/email/custom.html", {
            "company": ctx["company"], "company_profile": company, "paragraphs": _paragraphs(body, str(ctx.get("url", "")))}),
        "email_text": body,
    }


def _paragraphs(body: str, url: str):
    """Blank-line separated paragraphs; a paragraph that is only the link becomes a button."""
    out = []
    for block in [b.strip() for b in body.split("\n\n") if b.strip()]:
        out.append({"button": bool(url) and block == url, "text": block})
    return out


def _names(text):
    import string
    return [name for _, name, _, _ in string.Formatter().parse(text) if name]
