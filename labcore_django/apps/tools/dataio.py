"""Excel import (parties, items) and Tally XML export.

Import is two steps: read + check every row (nothing saved), then the user confirms and only the new, valid rows
are created. Existing rows are never changed: a row that matches one already in SparkVy is skipped.
"""
import datetime
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from django.db import transaction
from django.db.models import Q
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from apps.core import audit
from apps.core.models import AuditLog
from apps.items.forms import ItemForm
from apps.items.models import Item
from apps.parties.forms import PartyForm
from apps.parties.models import Party

MAX_ROWS = 2000
TRUE = {"yes", "y", "true", "1", "on"}

KINDS = {
    "parties": {
        "label": "Parties (customers and suppliers)", "form": PartyForm, "model": Party,
        "columns": ["party_name", "party_type", "phone_number", "email", "company_name", "contact_person", "gst_number", "pan_number",
                    "customer_category", "billing_address_line_1", "billing_address_line_2", "billing_city", "billing_state", "billing_pincode",
                    "opening_balance", "balance_type", "credit_days", "credit_limit", "notes"],
        "required": ["party_name", "phone_number"],
        "example": ["Arun Agro Research Centre", "customer", "9876543210", "accounts@arunagro.in", "Arun Agro Research Centre", "Arun",
                    "", "", "industry", "12 Main Road", "", "Coimbatore", "Tamil Nadu", "641001", "0", "receive", "30", "0", ""],
    },
    "items": {
        "label": "Items and services", "form": ItemForm, "model": Item,
        "columns": ["sku", "name", "item_type", "category", "hsn_sac", "unit", "tax_rate", "sale_price", "academy_price", "purchase_price",
                    "opening_stock", "reorder_level", "track_inventory", "barcode", "description"],
        "required": ["sku", "name"],
        "example": ["ACE-1L", "Acetone AR 1 L", "product", "Chemicals", "2914", "l", "18", "650", "", "480", "10", "3", "yes", "", ""],
    },
}


def template_workbook(kind) -> bytes:
    spec = KINDS[kind]
    wb = Workbook()
    ws = wb.active
    ws.title = kind.title()
    ws.append(spec["columns"])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    ws.append(spec["example"])
    notes = wb.create_sheet("How to fill")
    notes.append(["Column", "Required", "Allowed values"])
    form = spec["form"]()
    for name in spec["columns"]:
        field = form.fields.get(name)
        choices = ", ".join(str(v) for v, _ in getattr(field, "choices", []) if v) if hasattr(field, "choices") else ""
        notes.append([name, "yes" if name in spec["required"] else "", choices or ("yes / no" if field.__class__.__name__ == "BooleanField" else "")])
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.strftime("%Y-%m-%d")
    return str(value).strip()


def _prepare(form_class, raw: dict) -> dict:
    """Form data: field defaults, then the row. Choice cells may hold the value or its label; yes/no for ticks."""
    form = form_class()
    data = {}
    for name, field in form.fields.items():
        initial = field.initial
        if callable(initial):
            initial = initial()
        if initial not in (None, ""):
            data[name] = initial.value if hasattr(initial, "value") else initial
    for name, value in raw.items():
        field = form.fields.get(name)
        if field is None or value == "":
            continue
        if field.__class__.__name__ == "BooleanField":
            if value.lower() in TRUE:
                data[name] = "on"
            else:
                data.pop(name, None)
            continue
        choices = getattr(field, "choices", None)
        if choices:
            lookup = {str(label).lower(): v for v, label in choices if v != ""} | {str(v).lower(): v for v, _ in choices if v != ""}
            value = lookup.get(value.lower(), value)
        data[name] = value
    for name, field in form.fields.items():  # unticked boxes stay off unless the model default is on and the cell is blank
        if field.__class__.__name__ == "BooleanField" and name not in raw and field.initial:
            data[name] = "on"
    return data


def _duplicate(kind, data):
    if kind == "parties":
        q = Q(phone_number=data.get("phone_number", ""))
        if data.get("gst_number"):
            q |= Q(gst_number__iexact=data["gst_number"])
        return Party.objects.filter(q, is_deleted=False).first()
    return Item.objects.filter(Q(sku__iexact=data.get("sku", "")) | Q(name__iexact=data.get("name", "")), is_deleted=False).first()


def read(kind, upload):
    """[{row, data, status: new|duplicate|error, message}] for every filled row. Saves nothing."""
    spec = KINDS[kind]
    try:
        wb = load_workbook(upload, read_only=True, data_only=True)
    except Exception as error:  # noqa: BLE001 - any unreadable file is the same message to the user
        raise ValueError("That file could not be read. Save it as .xlsx (Excel) and try again.") from error
    ws = wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    header = [(_cell(h) or "").lower().replace(" ", "_") for h in next(rows, [])]
    missing = [c for c in spec["required"] if c not in header]
    if missing:
        raise ValueError(f"The first row must have the column names. Missing: {', '.join(missing)}. Download the template to see them.")
    out, seen = [], set()
    for number, values in enumerate(rows, start=2):
        raw = {h: _cell(v) for h, v in zip(header, values) if h in spec["columns"]}
        if not any(raw.values()):
            continue
        if len(out) >= MAX_ROWS:
            raise ValueError(f"Import up to {MAX_ROWS} rows at a time.")
        data = _prepare(spec["form"], raw)
        form = spec["form"](data=data)
        key = (data.get("sku") or data.get("phone_number") or "").lower()
        if not form.is_valid():
            message = "; ".join(f"{name}: {' '.join(errors)}" if name != "__all__" else " ".join(errors) for name, errors in form.errors.items())
            out.append({"row": number, "data": raw, "status": "error", "message": message})
        elif (existing := _duplicate(kind, form.cleaned_data)) is not None:
            out.append({"row": number, "data": raw, "status": "duplicate", "message": f"Already in SparkVy as “{existing}”. Skipped."})
        elif key and key in seen:
            out.append({"row": number, "data": raw, "status": "duplicate", "message": "Repeated in this file. Skipped."})
        else:
            seen.add(key)
            out.append({"row": number, "data": raw, "status": "new", "message": ""})
    return out


@transaction.atomic
def create(kind, rows, *, user):
    """Create the rows that are still new and valid. Checks again: something may have changed since the preview."""
    spec = KINDS[kind]
    made, skipped = [], 0
    for row in rows:
        data = _prepare(spec["form"], row["data"])
        form = spec["form"](data=data)
        if not form.is_valid() or _duplicate(kind, form.cleaned_data) is not None:
            skipped += 1
            continue
        obj = form.save(commit=False)
        obj.created_by = user
        obj.updated_by = user
        obj.save()
        made.append(obj)
    audit.record(AuditLog.Action.CREATE, object_type=f"import.{kind}", object_label=f"{len(made)} imported, {skipped} skipped",
                 changes={"created": len(made), "skipped": skipped})
    return made, skipped


# --------------------------------------------------------------------------- Tally XML

TALLY_VOUCHER_TYPES = {"invoice": "Sales", "credit_note": "Credit Note", "receipt": "Receipt", "purchase": "Purchase", "debit_note": "Debit Note",
                       "payment": "Payment", "expense": "Payment", "other_income": "Receipt", "contra": "Contra", "opening": "Journal",
                       "journal": "Journal", "reversal": "Journal"}
TALLY_GROUPS = {"cash": "Cash-in-Hand", "bank": "Bank Accounts", "debtors": "Sundry Debtors", "creditors": "Sundry Creditors",
                "output_cgst": "Duties & Taxes", "output_sgst": "Duties & Taxes", "output_igst": "Duties & Taxes", "input_cgst": "Duties & Taxes",
                "input_sgst": "Duties & Taxes", "input_igst": "Duties & Taxes", "rcm_payable": "Duties & Taxes", "tds_payable": "Duties & Taxes",
                "tds_receivable": "Current Assets", "advances": "Current Liabilities", "supplier_adv": "Loans & Advances (Asset)",
                "income": "Sales Accounts", "purchases": "Purchase Accounts", "round_off": "Indirect Incomes", "opening": "Capital Account"}
GROUP_FALLBACK = {"asset": "Current Assets", "liability": "Current Liabilities", "income": "Indirect Incomes", "expense": "Indirect Expenses",
                  "equity": "Capital Account"}


def _ledger_name(entry):
    if entry.party_id and entry.account.kind in ("debtors", "creditors", "advances", "supplier_adv"):
        return entry.party.party_name
    return entry.account.name


def _group(entry):
    if entry.party_id and entry.account.kind in ("debtors", "advances"):
        return "Sundry Debtors"
    if entry.party_id and entry.account.kind in ("creditors", "supplier_adv"):
        return "Sundry Creditors"
    return TALLY_GROUPS.get(entry.account.kind) or GROUP_FALLBACK.get(entry.account.group, "Suspense A/c")


def tally_xml(vouchers, company_name="") -> str:
    """Tally Prime / ERP 9 import file: ledger masters first, then one VOUCHER per SparkVy voucher.
    Tally signs amounts the other way round: a debit is negative with ISDEEMEDPOSITIVE=Yes."""
    vouchers = list(vouchers)
    ledgers = {}
    for v in vouchers:
        for e in v.entries.all():
            ledgers.setdefault(_ledger_name(e), _group(e))
    out = ['<?xml version="1.0" encoding="UTF-8"?>', "<ENVELOPE>", "<HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER>",
           "<BODY><IMPORTDATA><REQUESTDESC><REPORTNAME>All Masters</REPORTNAME>"
           + (f"<STATICVARIABLES><SVCURRENTCOMPANY>{escape(company_name)}</SVCURRENTCOMPANY></STATICVARIABLES>" if company_name else "")
           + "</REQUESTDESC><REQUESTDATA>"]
    for name, group in sorted(ledgers.items()):
        out.append(f'<TALLYMESSAGE xmlns:UDF="TallyUDF"><LEDGER NAME="{escape(name, {chr(34): "&quot;"})}" ACTION="Create">'
                   f"<NAME.LIST><NAME>{escape(name)}</NAME></NAME.LIST><PARENT>{escape(group)}</PARENT></LEDGER></TALLYMESSAGE>")
    for v in vouchers:
        vtype = TALLY_VOUCHER_TYPES.get(v.voucher_type, "Journal")
        out.append(f'<TALLYMESSAGE xmlns:UDF="TallyUDF"><VOUCHER VCHTYPE="{vtype}" ACTION="Create">'
                   f"<DATE>{v.date:%Y%m%d}</DATE><VOUCHERTYPENAME>{vtype}</VOUCHERTYPENAME>"
                   f"<VOUCHERNUMBER>{escape(v.reference or '')}</VOUCHERNUMBER><NARRATION>{escape(v.narration or '')}</NARRATION>")
        for e in v.entries.all():
            debit = e.debit > 0
            amount = (-e.debit if debit else e.credit).quantize(Decimal("0.01"))
            out.append(f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{escape(_ledger_name(e))}</LEDGERNAME>"
                       f"<ISDEEMEDPOSITIVE>{'Yes' if debit else 'No'}</ISDEEMEDPOSITIVE><AMOUNT>{amount}</AMOUNT></ALLLEDGERENTRIES.LIST>")
        out.append("</VOUCHER></TALLYMESSAGE>")
    out.append("</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>")
    return "\n".join(out)
