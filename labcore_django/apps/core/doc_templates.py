"""Templates for everything the system prints or sends (Settings → Templates).

Each *kind* (tax invoice, test report, sample label, report-ready message, ...) has several built-in *designs*.
A saved template is a design plus guided options: colours, fonts, titles, header/footer text, which parts show,
and for messages the wording. Users never edit template code, so a template cannot break printing and cannot
inject markup: every option is validated here, and every value is escaped where it is printed.
"""
import re
from dataclasses import dataclass, field

HEX_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
PLACEHOLDER = re.compile(r"\{(\w+)\}")

FONTS = {
    "sans": ('Sans-serif (Segoe UI / Arial)', '"Segoe UI", Arial, Helvetica, sans-serif'),
    "serif": ("Serif (Georgia / Cambria)", 'Georgia, Cambria, "Times New Roman", serif'),
    "wide": ("Wide (Verdana / Tahoma)", "Verdana, Tahoma, Geneva, sans-serif"),
}
PAGE_SIZES = [("A4", "A4"), ("A5", "A5"), ("Letter", "Letter")]
LABEL_SIZES = [("50x25", "50 × 25 mm (thermal)"), ("38x25", "38 × 25 mm (small thermal)"),
               ("100x50", "100 × 50 mm (large thermal)"), ("a4", "A4 sheet, 24 per page")]
LABEL_MM = {"50x25": (50, 25), "38x25": (38, 25), "100x50": (100, 50), "a4": (63, 33)}


@dataclass(frozen=True)
class Option:
    key: str
    label: str
    type: str  # colour | choice | text | textarea | bool
    help: str = ""
    max_length: int = 0
    choices: tuple = ()
    group: str = "Options"


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    family: str  # billing | report | label | message
    description: str
    placeholders: tuple = ()
    title: str = ""


# ---- options per family ------------------------------------------------------------------------------------
LOOK, HEADER, TABLE, TOTALS, FOOTER = "Look and colour", "Header", "Items table", "Totals and payment", "Footer and signature"
SWATCHES = ("#004c91", "#1f2937", "#0f766e", "#15803d", "#7c2d12", "#b91c1c", "#6d28d9", "#c2410c", "#0e7490", "#be185d")
PRINT_OPTIONS = [
    Option("accent_color", "Main colour", "colour", "Headings, lines and table headers.", group=LOOK),
    Option("font", "Font", "choice", choices=tuple((k, v[0]) for k, v in FONTS.items()), group=LOOK),
    Option("page_size", "Paper size", "choice", choices=tuple(PAGE_SIZES), group=LOOK),
    Option("title", "Title on the page", "text", "Leave blank to use the standard title.", 40, group=HEADER),
    Option("header_note", "Note under the header", "text", "For example an accreditation or registration number.", 200, group=HEADER),
    Option("show_logo", "Show company logo", "bool", group=HEADER),
    Option("footer_text", "Footer text", "textarea", "Printed at the bottom of every copy.", 400, group=FOOTER),
    Option("show_signature", "Show signature image", "bool", group=FOOTER),
    Option("signatory_label", "Signature caption", "text", "", 60, group=FOOTER),
    Option("quote_text", "Quote or thank-you line", "text",
           "A short line printed under the document in the design's style, e.g. “Precision you can trust.” Leave blank for none.",
           160, group=FOOTER),
]
BILLING_OPTIONS = PRINT_OPTIONS + [
    Option("text_size", "Print text size", "choice", choices=(("small", "Small"), ("normal", "Normal"), ("large", "Large")), group=LOOK),
    Option("table_style", "Item table style", "choice", group=LOOK,
           choices=(("lines", "Lines between rows"), ("striped", "Striped rows"), ("grid", "Full grid (boxed)"))),
    Option("header_align", "Company name position", "choice", choices=(("left", "Left, title on the right"), ("center", "Centred")), group=HEADER),
    Option("show_company_contact", "Show company address and phone", "bool", group=HEADER),
    Option("top_margin", "Space at the top for letterhead", "choice", "For printing on pre-printed letterhead paper.", group=HEADER,
           choices=(("0", "None"), ("20", "20 mm"), ("30", "30 mm"), ("40", "40 mm"), ("50", "50 mm"))),
    Option("show_hsn", "Show SAC/HSN column", "bool", group=TABLE),
    Option("show_discount", "Show discount column", "bool", group=TABLE),
    Option("show_total_qty", "Show total quantity", "bool", group=TABLE),
    Option("show_tax_summary", "Show GST rate summary", "bool", group=TOTALS),
    Option("show_amount_words", "Show amount in words", "bool", group=TOTALS),
    Option("show_bank", "Show bank details", "bool", group=TOTALS),
    Option("show_upi_qr", "Show UPI payment QR", "bool", "Invoices and proformas with an amount due.", group=TOTALS),
    Option("show_terms", "Show terms and conditions", "bool", group=FOOTER),
    Option("show_receiver_sign", "Show receiver's signature box", "bool", group=FOOTER),
]
REPORT_OPTIONS = PRINT_OPTIONS + [
    Option("show_customer", "Show customer details", "bool", group="Report sections"),
    Option("show_sample", "Show sample details", "bool", group="Report sections"),
    Option("show_intake", "Show customer's form answers", "bool", group="Report sections"),
    Option("show_dates", "Show received / tested dates", "bool", group="Report sections"),
    Option("show_analyst", "Show analyst name", "bool", group="Report sections"),
    Option("show_notes", "Show lab notes", "bool", group="Report sections"),
    Option("signatory_name", "Signatory name and designation", "text", "e.g. Dr. A. Kumar, Technical Manager", 120, group=FOOTER),
    Option("disclaimer", "Disclaimer", "textarea", "Printed above the footer.", 1000, group=FOOTER),
]
LABEL_OPTIONS = [
    Option("label_size", "Label size", "choice", choices=tuple(LABEL_SIZES)),
    Option("show_customer", "Show customer name", "bool"),
    Option("show_material", "Show material", "bool"),
    Option("show_tests", "Show tests", "bool"),
    Option("show_date", "Show date", "bool"),
]
MESSAGE_OPTIONS = [
    Option("email_subject", "Email subject", "text", "", 150),
    Option("email_body", "Email text", "textarea", "A line that is only {url} becomes a button.", 3000),
    Option("sms_text", "SMS text", "textarea", "SMS wording must also be registered with DLT (India) before it is sent.", 480),
    Option("whatsapp_name", "WhatsApp template name", "text",
           "Name of the template approved in the WhatsApp console. Leave blank for the standard one.", 60),
]
OPTIONS = {"billing": BILLING_OPTIONS, "report": REPORT_OPTIONS, "label": LABEL_OPTIONS, "message": MESSAGE_OPTIONS}

# ---- kinds ------------------------------------------------------------------------------------------------
KINDS = {k.key: k for k in [
    Kind("invoice", "Tax invoice", "billing", "Invoices you issue to customers.", title="Tax invoice"),
    Kind("quotation", "Quotation", "billing", "Price quotations.", title="Quotation"),
    Kind("proforma", "Proforma invoice", "billing", "Advance-payment requests.", title="Proforma invoice"),
    Kind("credit_note", "Credit note", "billing", "Credit notes against invoices.", title="Credit note"),
    Kind("sale_order", "Sale order", "billing", "Orders confirmed by customers, before delivery or invoice.", title="Sale order"),
    Kind("challan", "Delivery challan", "billing", "Goods sent without a tax invoice yet.", title="Delivery challan"),
    Kind("receipt", "Payment receipt", "billing", "Receipts for money received.", title="Payment receipt"),
    Kind("test_report", "Test report", "report", "Report printed from a test's entered results.", title="Test report"),
    Kind("label", "Sample label", "label", "QR labels stuck on sample containers (web and desktop)."),
    Kind("msg_form_link", "Form link message", "message", "Sent with the customer's sample request form link.",
         ("name", "company", "url", "expires", "tests")),
    Kind("msg_report_ready", "Report ready message", "message", "Sent when a test report is uploaded.",
         ("name", "company", "sample_code", "test", "url")),
    Kind("msg_document_share", "Invoice / quotation share message", "message", "Sent with a billing document link.",
         ("name", "company", "doc_title", "number", "amount", "url", "expires")),
    Kind("msg_payment_reminder", "Payment reminder message", "message", "Sent for overdue invoices (automatic or Run now).",
         ("name", "company", "number", "amount", "due_date", "days", "url")),
]}
GROUPS = [
    ("billing", "Billing documents", "Invoices, quotations, proformas, credit notes and payment receipts."),
    ("report", "Test reports", "The report printed from a test's results."),
    ("label", "Sample labels", "Labels printed from the web and from the desktop app."),
    ("message", "Customer messages", "Email, SMS and WhatsApp wording."),
]

# ---- designs and their defaults -----------------------------------------------------------------------------
_PRINT_BASE = {"font": "sans", "page_size": "A4", "title": "", "header_note": "", "footer_text": "This is a computer-generated document.",
               "show_logo": True, "show_signature": True, "signatory_label": "Authorised signatory", "quote_text": ""}
_BILLING_BASE = {**_PRINT_BASE, "show_bank": True, "show_upi_qr": True, "show_hsn": True, "show_discount": True,
                 "show_tax_summary": True, "show_amount_words": True, "text_size": "normal", "table_style": "lines",
                 "header_align": "left", "show_company_contact": True, "top_margin": "0", "show_total_qty": False,
                 "show_terms": True, "show_receiver_sign": False}
_REPORT_BASE = {**_PRINT_BASE, "footer_text": "This report relates only to the sample tested. It shall not be reproduced except in full "
                                              "without written approval of the laboratory.",
                "show_customer": True, "show_sample": True, "show_intake": True, "show_dates": True, "show_analyst": True,
                "show_notes": True, "signatory_name": "", "signatory_label": "Authorised signatory",
                "disclaimer": "Results are based on the sample as received."}
_LABEL_BASE = {"label_size": "50x25", "show_customer": True, "show_material": True, "show_tests": True, "show_date": True}

DESIGNS = {
    "billing": {
        "classic": ("Classic", "Plain and formal, grey table headers.", {**_BILLING_BASE, "accent_color": "#1f2937"}),
        "modern": ("Modern", "Coloured band and table headers.", {**_BILLING_BASE, "accent_color": "#0f766e"}),
        "elegant": ("Elegant", "Serif headings, thin coloured rules.", {**_BILLING_BASE, "accent_color": "#7c2d12", "font": "serif"}),
        "compact": ("Compact", "A5, smaller type, one column of parties.", {**_BILLING_BASE, "accent_color": "#172b57", "page_size": "A5"}),
        "bold": ("Bold header", "Solid colour header with the company name in white.",
                 {**_BILLING_BASE, "accent_color": "#004c91", "table_style": "striped"}),
        "gst": ("GST boxed", "The familiar Indian tax-invoice grid: every part in a box.",
                {**_BILLING_BASE, "accent_color": "#1f2937", "table_style": "grid", "show_receiver_sign": True, "show_total_qty": True}),
        "minimal": ("Minimal", "No boxes, plenty of white space, a large total.", {**_BILLING_BASE, "accent_color": "#0e7490"}),
        "stripe": ("Professional", "Colour side bar and title block, striped rows.",
                   {**_BILLING_BASE, "accent_color": "#6d28d9", "table_style": "striped"}),
        "royal": ("Royal", "Navy and gold, serif capitals, a fine double rule.",
                  {**_BILLING_BASE, "accent_color": "#1e3a5f", "font": "serif", "header_align": "center",
                   "quote_text": "Thank you for your trust."}),
        "corporate": ("Corporate", "Tinted header panel, rounded table, title in a colour tab.",
                      {**_BILLING_BASE, "accent_color": "#004c91"}),
        "aurora": ("Aurora", "Soft colour-gradient header with white lettering, rounded cards.",
                   {**_BILLING_BASE, "accent_color": "#0f766e", "table_style": "striped"}),
        "letterhead": ("Letterhead", "Centred letterhead with a matching band at the foot.",
                       {**_BILLING_BASE, "accent_color": "#9a3412", "header_align": "center"}),
        "ledger": ("Ledger", "Warm paper tone, ruled like an account book, figures in a typewriter face.",
                   {**_BILLING_BASE, "accent_color": "#3f3f46", "table_style": "grid"}),
        "spotlight": ("Spotlight", "A bold colour block for the title and amount due.",
                      {**_BILLING_BASE, "accent_color": "#be185d"}),
        "outline": ("Outline", "Light and airy: thin rounded outlines, nothing filled.",
                    {**_BILLING_BASE, "accent_color": "#2563eb"}),
        "nordic": ("Nordic", "Calm grey blocks, small tracked labels, a large light total.",
                   {**_BILLING_BASE, "accent_color": "#334155"}),
        "heritage": ("Heritage", "Ornamental page border, serif type, certificate feel.",
                     {**_BILLING_BASE, "accent_color": "#7c2d12", "font": "serif", "header_align": "center",
                      "quote_text": "With gratitude for your continued association."}),
        "laboratory": ("Laboratory", "Fine graph-paper header and precise figures, made for a lab.",
                       {**_BILLING_BASE, "accent_color": "#0e7490", "table_style": "striped",
                        "quote_text": "Precision you can trust."}),
    },
    "report": {
        "standard": ("Standard", "Clean report with sections.", {**_REPORT_BASE, "accent_color": "#172b57"}),
        "certificate": ("Certificate", "Bordered certificate look, centred title.",
                        {**_REPORT_BASE, "accent_color": "#7c2d12", "font": "serif", "title": "Test certificate"}),
        "compact": ("Compact", "One page, results first.", {**_REPORT_BASE, "accent_color": "#0f766e", "show_intake": False}),
        "modern": ("Modern", "Colour header panel, rounded result table, clear sections.", {**_REPORT_BASE, "accent_color": "#004c91"}),
        "scientific": ("Scientific", "Graph-paper header and precise figures, for analytical results.",
                       {**_REPORT_BASE, "accent_color": "#0e7490", "quote_text": "Precision you can trust."}),
        "prestige": ("Prestige", "Navy and gold, serif, centred: for formal certificates of analysis.",
                     {**_REPORT_BASE, "accent_color": "#1e3a5f", "font": "serif", "title": "Certificate of analysis"}),
    },
    "label": {
        "standard": ("50 × 25 mm", "The usual thermal label.", {**_LABEL_BASE}),
        "small": ("38 × 25 mm", "Small vials: code and material only.",
                  {**_LABEL_BASE, "label_size": "38x25", "show_customer": False, "show_tests": False}),
        "large": ("100 × 50 mm", "Large containers, everything shown.", {**_LABEL_BASE, "label_size": "100x50"}),
        "sheet": ("A4 sheet", "24 labels per A4 page for office printers.", {**_LABEL_BASE, "label_size": "a4"}),
    },
}

MESSAGE_DESIGNS = {
    "msg_form_link": {
        "formal": ("Formal", "", {
            "email_subject": "Sample analysis request form from {company}",
            "email_body": "Dear {name},\n\nPlease fill in your sample test request form for {tests}:\n\n{url}\n\n"
                          "This link works once and is valid until {expires}. Please do not forward it.\n\n{company}",
            "sms_text": "Dear {name}, please fill your sample test request for {company}: {url} (valid till {expires})",
            "whatsapp_name": ""}),
        "friendly": ("Friendly", "", {
            "email_subject": "Your sample request form – {company}",
            "email_body": "Hi {name},\n\nThanks for choosing {company}! Tell us about your samples here:\n\n{url}\n\n"
                          "The link is valid until {expires}. Any questions, just reply to this email.\n\nTeam {company}",
            "sms_text": "Hi {name}, fill your sample form for {company} here: {url} (valid till {expires})",
            "whatsapp_name": ""}),
    },
    "msg_report_ready": {
        "formal": ("Formal", "", {
            "email_subject": "Test report ready: {sample_code}",
            "email_body": "Dear {name},\n\nThe {test} report for sample {sample_code} is ready. View it in the customer portal:\n\n"
                          "{url}\n\n{company}",
            "sms_text": "Dear {name}, the {test} report for sample {sample_code} is ready. View it at {url}",
            "whatsapp_name": ""}),
        "friendly": ("Friendly", "", {
            "email_subject": "Good news – your {test} report is ready",
            "email_body": "Hi {name},\n\nYour {test} report for sample {sample_code} is ready to download:\n\n{url}\n\n"
                          "Thank you for working with us.\n\nTeam {company}",
            "sms_text": "Hi {name}, your {test} report for {sample_code} is ready: {url}",
            "whatsapp_name": ""}),
    },
    "msg_document_share": {
        "formal": ("Formal", "", {
            "email_subject": "{doc_title} {number} from {company}",
            "email_body": "Dear {name},\n\nPlease find your {doc_title} {number} for Rs {amount}:\n\n{url}\n\n"
                          "The link works until {expires}.\n\n{company}",
            "sms_text": "Dear {name}, your {doc_title} {number} for Rs {amount} from {company}: {url}",
            "whatsapp_name": ""}),
        "friendly": ("Friendly", "", {
            "email_subject": "Your {doc_title} {number} – {company}",
            "email_body": "Hi {name},\n\nHere is your {doc_title} {number} for Rs {amount}:\n\n{url}\n\n"
                          "The link works until {expires}. Thank you!\n\nTeam {company}",
            "sms_text": "Hi {name}, {doc_title} {number} for Rs {amount} from {company}: {url}",
            "whatsapp_name": ""}),
    },
    "msg_payment_reminder": {
        "formal": ("Formal", "", {
            "email_subject": "Payment reminder: invoice {number} – {company}",
            "email_body": "Dear {name},\n\nThis is a reminder that invoice {number} for Rs {amount} was due on {due_date} "
                          "({days} days ago).\n\n{url}\n\nPlease ignore this message if you have already paid.\n\n{company}",
            "sms_text": "Dear {name}, invoice {number} for Rs {amount} from {company} was due on {due_date}. {url}",
            "whatsapp_name": ""}),
        "friendly": ("Friendly", "", {
            "email_subject": "A gentle reminder – invoice {number}",
            "email_body": "Hi {name},\n\nJust a reminder that invoice {number} for Rs {amount} was due on {due_date}.\n\n{url}\n\n"
                          "If you have already paid, thank you, and please ignore this.\n\nTeam {company}",
            "sms_text": "Hi {name}, invoice {number} for Rs {amount} from {company} was due {due_date}. {url}",
            "whatsapp_name": ""}),
    },
}


def designs_for(kind_key: str) -> dict:
    kind = KINDS[kind_key]
    if kind.family == "message":
        return MESSAGE_DESIGNS[kind_key]
    return DESIGNS[kind.family]


def default_design(kind_key: str) -> str:
    return next(iter(designs_for(kind_key)))


def options_for(kind_key: str) -> list[Option]:
    return OPTIONS[KINDS[kind_key].family]


def defaults(kind_key: str, design: str) -> dict:
    designs = designs_for(kind_key)
    return dict((designs.get(design) or designs[default_design(kind_key)])[2])


def effective(kind_key: str, design: str, stored: dict) -> dict:
    """Design defaults overlaid with the saved options that are still valid."""
    values = defaults(kind_key, design)
    for option in options_for(kind_key):
        if option.key in (stored or {}):
            try:
                values[option.key] = clean_value(kind_key, option, stored[option.key])
            except ValueError:
                pass  # an old or tampered value: keep the design default
    if KINDS[kind_key].family in ("billing", "report"):
        values["font_stack"] = FONTS[values["font"]][1]
        values["display_title"] = values["title"] or KINDS[kind_key].title
    if KINDS[kind_key].family == "label":
        values["width_mm"], values["height_mm"] = LABEL_MM[values["label_size"]]
    return values


def clean_value(kind_key: str, option: Option, value):
    """Validate one option value; raise ValueError with a message people can act on."""
    if option.type == "bool":
        return bool(value)
    value = "" if value is None else str(value)
    if option.type == "colour":
        if not HEX_COLOUR.match(value):
            raise ValueError("Use a colour like #1f2937.")
        return value.lower()
    if option.type == "choice":
        if value not in {c[0] for c in option.choices}:
            raise ValueError("Choose one of the listed values.")
        return value
    value = value.replace("\r\n", "\n").strip()
    if option.max_length and len(value) > option.max_length:
        raise ValueError(f"Keep it to {option.max_length} characters.")
    if option.type == "text":
        value = " ".join(value.split())
    if option.key == "whatsapp_name" and value and not re.fullmatch(r"[a-z0-9_]{1,60}", value):
        raise ValueError("WhatsApp template names use lower-case letters, digits and _ only.")
    kind = KINDS[kind_key]
    if kind.family == "message":
        unknown = sorted({name for name in PLACEHOLDER.findall(value) if name not in kind.placeholders})
        if unknown:
            raise ValueError("Unknown field " + ", ".join("{" + n + "}" for n in unknown) + ". You can use: "
                             + ", ".join("{" + p + "}" for p in kind.placeholders))
    return value


def fill(text: str, context: dict, allowed) -> str:
    """Replace {name} placeholders. Only listed names are replaced; nothing else in the text is evaluated."""
    return PLACEHOLDER.sub(lambda m: str(context.get(m.group(1), "")) if m.group(1) in allowed else m.group(0), text)


def builtin_rows():
    """(kind, design, name) for every built-in template, in display order."""
    for kind_key in KINDS:
        for design, (name, _desc, _values) in designs_for(kind_key).items():
            yield kind_key, design, name
