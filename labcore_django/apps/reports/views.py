"""Reports screens. Read-only; every view needs billing.view_reports."""
import datetime
import json
from io import BytesIO

from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font

from apps.billing import pdf
from apps.core import audit
from apps.core.exports import _safe, xlsx_response
from apps.core.models import AuditLog, CompanyProfile
from apps.ledger.models import FinancialYear
from apps.parties.models import Party

from . import data

REPORTS = [
    ("profit_loss", "Profit and loss", "Income, purchases and expenses for any period, and what is left as profit."),
    ("balance_sheet", "Balance sheet", "What SparkVy owns and owes on a date: cash, bank, dues, GST, capital."),
    ("purchase_register", "Purchase register", "Every posted purchase bill and return, with tax split."),
    ("sales_register", "Sales register", "Every issued invoice and credit note, with tax split."),
    ("gstr1", "GSTR-1", "B2B, B2CL, B2CS, credit notes, HSN/SAC and document summary for a month. Excel and JSON."),
    ("gstr3b", "GSTR-3B", "Outward tax, reverse charge, input tax credit and the tax to pay for a month."),
    ("hsn", "HSN / SAC summary", "Taxable value and tax by SAC code and rate."),
    ("outstanding", "Outstanding and ageing", "What each customer owes, by days past due."),
    ("party_ledger", "Customer ledger and statement", "Running balance for one customer; statement PDF."),
    ("day_book", "Day book", "Every accounting voucher, day by day."),
    ("trial_balance", "Trial balance", "Debit and credit balance of every account."),
]

guard = permission_required("billing.view_reports", raise_exception=True)


def _date(value, default):
    try:
        return datetime.date.fromisoformat(value) if value else default
    except ValueError:
        return default


def _range(request):
    today = timezone.localdate()
    start = _date(request.GET.get("from"), FinancialYear.bounds(today)[0])
    end = _date(request.GET.get("to"), today)
    return (start, end) if start <= end else (end, start)


def _period(request):
    value = request.GET.get("period") or timezone.localdate().strftime("%Y-%m")
    try:
        start, end = data.month_bounds(value)
    except ValueError:
        value = timezone.localdate().strftime("%Y-%m")
        start, end = data.month_bounds(value)
    return value, start, end


def _ctx(**extra):
    return {"active_module": "reports", "reports": REPORTS, **extra}


def _workbook(name, sheets):
    """sheets: [(title, headers, rows)] -> one .xlsx download."""
    wb = Workbook()
    wb.remove(wb.active)
    total = 0
    for title, headers, rows in sheets:
        ws = wb.create_sheet(title[:31])
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in rows:
            ws.append([_safe(v) for v in row])
            total += 1
        ws.freeze_panes = "A2"
    buffer = BytesIO()
    wb.save(buffer)
    response = HttpResponse(buffer.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="{name}.xlsx"'
    audit.record(AuditLog.Action.EXPORT, object_type=name, object_label=f"{total} rows")
    return response


def _xlsx(request):
    return request.GET.get("export") == "xlsx"


@guard
def index(request):
    return render(request, "reports/index.html", _ctx(page_title="Reports"))


@guard
def sales_register(request):
    start, end = _range(request)
    rows, totals = data.sales_register(start, end)
    if _xlsx(request):
        return xlsx_response(f"sales-register-{start}-{end}", ["Type", "Number", "Date", "Customer", "GSTIN", "Place of supply", "Taxable", "CGST",
                                                               "SGST", "IGST", "Round off", "Total"],
                             ([r["doc"].get_doc_type_display(), r["doc"].number, r["doc"].date, r["doc"].party_name, r["doc"].party_gstin,
                               r["doc"].place_of_supply, r["taxable"], r["cgst"], r["sgst"], r["igst"], r["round_off"], r["total"]] for r in rows),
                             "Sales register")
    return render(request, "reports/sales_register.html", _ctx(page_title="Sales register", start=start, end=end, rows=rows, totals=totals))


GSTR1_DOC_HEADERS = ["Number", "Date", "Invoice value", "Place of supply", "Reverse charge", "Rate", "Taxable", "IGST", "CGST", "SGST"]


def _doc_cells(r):
    return [r["number"], r["date"], r["value"], f'{r["pos"]}-{r["pos_name"]}', r["reverse_charge"], r["rate"], r["taxable"], r["igst"], r["cgst"], r["sgst"]]


@guard
def gstr1(request):
    period, start, end = _period(request)
    report = data.gstr1(start, end)
    if request.GET.get("export") == "json":
        body = json.dumps(data.gstr1_json(report), indent=2)
        audit.record(AuditLog.Action.EXPORT, object_type="gstr1-json", object_label=period)
        response = HttpResponse(body, content_type="application/json")
        response["Content-Disposition"] = f'attachment; filename="GSTR1-{period}.json"'
        return response
    if _xlsx(request):
        return _workbook(f"GSTR1-{period}", [
            ("b2b", ["GSTIN", "Name"] + GSTR1_DOC_HEADERS, ([r["gstin"], r["name"]] + _doc_cells(r) for r in report.b2b)),
            ("b2cl", ["Name"] + GSTR1_DOC_HEADERS, ([r["name"]] + _doc_cells(r) for r in report.b2cl)),
            ("b2cs", ["Type", "Place of supply", "Rate", "Taxable", "IGST", "CGST", "SGST"],
             (["OE", f'{r["pos"]}-{r["pos_name"]}', r["rate"], r["taxable"], r["igst"], r["cgst"], r["sgst"]] for r in report.b2cs)),
            ("cdnr", ["GSTIN", "Name", "Original invoice", "Original date"] + GSTR1_DOC_HEADERS,
             ([r["gstin"], r["name"], r["original_number"], r["original_date"]] + _doc_cells(r) for r in report.cdnr)),
            ("cdnur", ["Type", "Original invoice", "Original date"] + GSTR1_DOC_HEADERS,
             ([r["type"], r["original_number"], r["original_date"]] + _doc_cells(r) for r in report.cdnur)),
            ("exemp", ["Supply", "Nil rated"], ([k, v] for k, v in report.nil.items())),
            ("hsn", ["SAC/HSN", "UQC", "Qty", "Rate", "Total value", "Taxable", "IGST", "CGST", "SGST"],
             ([r["code"], r["uqc"], r["qty"], r["rate"], r["value"], r["taxable"], r["igst"], r["cgst"], r["sgst"]] for r in report.hsn)),
            ("docs", ["Nature", "From", "To", "Total", "Cancelled", "Net issued"],
             ([d["label"], d["from"], d["to"], d["total"], d["cancelled"], d["net"]] for d in report.docs)),
        ])
    return render(request, "reports/gstr1.html", _ctx(page_title=f"GSTR-1 {period}", period=period, start=start, end=end, r=report,
                                                     company=CompanyProfile.get()))


@guard
def gstr3b(request):
    period, start, end = _period(request)
    report = data.gstr3b(start, end)
    inward = data.gstr3b_inward(start, end)
    if _xlsx(request):
        o = report["outward"]
        i = inward
        return _workbook(f"GSTR3B-{period}", [
            ("3.1", ["Nature of supplies", "Taxable", "IGST", "CGST", "SGST", "Cess"],
             [["(a) Outward taxable supplies (other than zero rated, nil rated and exempted)", o["taxable"], o["igst"], o["cgst"], o["sgst"], 0],
              ["(c) Other outward supplies (nil rated, exempted)", report["nil"], 0, 0, 0, 0],
              ["(d) Inward supplies (liable to reverse charge)", i["rcm"]["taxable"], i["rcm"]["igst"], i["rcm"]["cgst"], i["rcm"]["sgst"], 0]]),
            ("4 ITC", ["Details", "IGST", "CGST", "SGST", "Cess"],
             [["(A)(3) Inward supplies liable to reverse charge", i["itc_rcm"]["igst"], i["itc_rcm"]["cgst"], i["itc_rcm"]["sgst"], 0],
              ["(A)(5) All other ITC", i["itc_other"]["igst"], i["itc_other"]["cgst"], i["itc_other"]["sgst"], 0],
              ["(C) Net ITC available", i["itc_net"]["igst"], i["itc_net"]["cgst"], i["itc_net"]["sgst"], 0]]),
            ("3.2", ["Place of supply", "Taxable (unregistered persons)", "IGST"],
             ([f'{r["pos"]}-{r["pos_name"]}', r["taxable"], r["igst"]] for r in report["unregistered"])),
        ])
    o = report["outward"]
    payable = [{"head": h, "output": o[k], "rcm": inward["rcm"][k], "itc": inward["itc_net"][k]} for h, k in (("IGST", "igst"), ("CGST", "cgst"), ("SGST", "sgst"))]
    for p in payable:
        p["net"] = p["output"] + p["rcm"] - p["itc"]
    return render(request, "reports/gstr3b.html", _ctx(page_title=f"GSTR-3B {period}", period=period, start=start, end=end, r=report,
                                                       i=inward, payable=payable))


@guard
def hsn(request):
    start, end = _range(request)
    rows = data.hsn_summary(start, end)
    if _xlsx(request):
        return xlsx_response(f"hsn-summary-{start}-{end}", ["SAC/HSN", "UQC", "Qty", "Rate", "Total value", "Taxable", "IGST", "CGST", "SGST"],
                             ([r["code"], r["uqc"], r["qty"], r["rate"], r["value"], r["taxable"], r["igst"], r["cgst"], r["sgst"]] for r in rows), "HSN")
    return render(request, "reports/hsn.html", _ctx(page_title="HSN / SAC summary", start=start, end=end, rows=rows))


@guard
def outstanding(request):
    as_of = _date(request.GET.get("as_of"), timezone.localdate())
    rows, totals = data.ageing(as_of)
    if _xlsx(request):
        return xlsx_response(f"outstanding-{as_of}", ["Customer", "Invoice", "Date", "Due", "Days overdue", "Balance", "Bucket"],
                             ([p["name"], i["doc"].number, i["doc"].date, i["doc"].due_date, i["days"], i["doc"].balance_due, dict(data.BUCKETS)[i["bucket"]]]
                              for p in rows for i in p["invoices"]), "Outstanding")
    return render(request, "reports/outstanding.html", _ctx(page_title="Outstanding and ageing", as_of=as_of, rows=rows, totals=totals,
                                                          buckets=data.BUCKETS))


@guard
def party_ledger(request, pk=None):
    pk = pk or request.GET.get("party")
    parties = Party.objects.filter(is_deleted=False).order_by("party_name")
    if not pk:
        return render(request, "reports/party_ledger.html", _ctx(page_title="Customer ledger", parties=parties))
    party = get_object_or_404(Party, pk=pk)
    start, end = _range(request)
    ledger = data.party_ledger(party, start, end)
    context = _ctx(page_title=f"Ledger · {party.party_name}", party=party, parties=parties, start=start, end=end, ledger=ledger,
                   company=CompanyProfile.get(), today=timezone.localdate())
    if _xlsx(request):
        return xlsx_response(f"ledger-{party.party_name[:30]}-{start}-{end}", ["Date", "Type", "Reference", "Narration", "Account", "Debit", "Credit", "Balance"],
                             [[start, "Opening balance", "", "", "", "", "", ledger["opening"]]] +
                             [[r["date"], r["type"], r["reference"], r["narration"], r["account"], r["debit"], r["credit"], r["balance"]] for r in ledger["rows"]],
                             "Ledger")
    if request.GET.get("format") == "pdf":
        try:
            body = pdf.statement_pdf(context)
        except pdf.PdfUnavailable as error:
            messages.error(request, str(error))
            return redirect(request.path + f"?from={start}&to={end}")
        audit.record(AuditLog.Action.FILE_DOWNLOAD, party, changes={"statement": [str(start), str(end)]})
        response = HttpResponse(body, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="Statement {start} to {end}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response
    if request.GET.get("format") == "html":
        return render(request, "billing/pdf/statement.html", context)
    return render(request, "reports/party_ledger.html", context)


@guard
def day_book(request):
    start, end = _range(request)
    if not request.GET.get("from"):
        start = end
    vouchers = data.day_book(start, end)
    if _xlsx(request):
        return xlsx_response(f"day-book-{start}-{end}", ["Date", "Voucher", "Reference", "Narration", "Account", "Customer", "Debit", "Credit"],
                             ([v.date, v.get_voucher_type_display(), v.reference, v.narration, e.account.name, e.party.party_name if e.party else "",
                               e.debit, e.credit] for v in vouchers for e in v.entries.all()), "Day book")
    return render(request, "reports/day_book.html", _ctx(page_title="Day book", start=start, end=end, vouchers=vouchers))


@guard
def trial_balance(request):
    upto = _date(request.GET.get("to"), timezone.localdate())
    rows, total_d, total_c = data.trial_balance(upto)
    if _xlsx(request):
        return xlsx_response(f"trial-balance-{upto}", ["Code", "Account", "Debit", "Credit"],
                             [[r["account"].code, r["account"].name, r["debit"], r["credit"]] for r in rows] + [["", "Total", total_d, total_c]],
                             "Trial balance")
    return render(request, "reports/trial_balance.html", _ctx(page_title="Trial balance", upto=upto, rows=rows, total_d=total_d, total_c=total_c))


@guard
def profit_loss(request):
    start, end = _range(request)
    report = data.profit_and_loss(start, end)
    if _xlsx(request):
        rows = []
        for s in report["sections"]:
            rows.append([s["title"], "", ""])
            rows += [["", f'{r["account"].code} {r["account"].name}', r["amount"]] for r in s["rows"]]
            rows.append(["", f'Total {s["title"].lower()}', s["total"]])
        rows += [["Gross profit (testing income − purchases)", "", report["gross_profit"]], ["Net profit", "", report["net_profit"]]]
        return xlsx_response(f"profit-and-loss-{start}-{end}", ["Section", "Account", "Amount"], rows, "Profit and loss")
    return render(request, "reports/profit_loss.html", _ctx(page_title="Profit and loss", start=start, end=end, r=report))


@guard
def balance_sheet(request):
    as_of = _date(request.GET.get("to"), timezone.localdate())
    report = data.balance_sheet(as_of)
    if _xlsx(request):
        rows = [["Assets", f'{r["account"].code} {r["account"].name}', r["amount"]] for r in report["assets"]]
        rows.append(["Assets", "Total", report["total_assets"]])
        rows += [["Liabilities", f'{r["account"].code} {r["account"].name}', r["amount"]] for r in report["liabilities"]]
        rows += [["Capital", f'{r["account"].code} {r["account"].name}', r["amount"]] for r in report["capital"]]
        rows += [["Capital", "Profit to date", report["profit"]], ["Liabilities and capital", "Total", report["total_right"]]]
        return xlsx_response(f"balance-sheet-{as_of}", ["Side", "Account", "Amount"], rows, "Balance sheet")
    return render(request, "reports/balance_sheet.html", _ctx(page_title="Balance sheet", upto=as_of, r=report))


@guard
def purchase_register(request):
    start, end = _range(request)
    rows, totals = data.purchase_register(start, end)
    if _xlsx(request):
        return xlsx_response(f"purchase-register-{start}-{end}",
                             ["Date", "Our no.", "Supplier bill no.", "Type", "Supplier", "GSTIN", "Reverse charge", "ITC", "Taxable", "CGST", "SGST", "IGST", "Total"],
                             [[r["bill"].date, r["bill"].number, r["bill"].supplier_invoice_no, r["bill"].get_doc_type_display(), r["bill"].party_name,
                               r["bill"].party_gstin, "Yes" if r["bill"].reverse_charge else "", "Yes" if r["bill"].itc_eligible else "No",
                               r["taxable"], r["cgst"], r["sgst"], r["igst"], r["total"]] for r in rows]
                             + [["", "", "", "", "Total", "", "", "", totals["taxable"], totals["cgst"], totals["sgst"], totals["igst"], totals["total"]]],
                             "Purchase register")
    return render(request, "reports/purchase_register.html", _ctx(page_title="Purchase register", start=start, end=end, rows=rows, totals=totals))
