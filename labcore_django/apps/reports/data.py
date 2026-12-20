"""Report data for SparkVy Billing. Pure queries: no writes, no request objects.

Every money figure comes from issued documents (draft and cancelled are left out) or from ledger entries.
Credit notes reduce sales: they are shown as negative rows in the sales register and in their own GSTR-1
tables (CDNR / CDNUR), or net against B2CS for small unregistered sales, as the GST portal expects.
"""
import datetime
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce

from apps.billing.models import Document, Line
from apps.core.models import CompanyProfile
from apps.gst.states import name_of
from apps.ledger.models import Account, Entry, Voucher

ZERO = Decimal("0.00")
B2CL_LIMIT = Decimal("100000")  # inter-state invoice to an unregistered buyer above this goes to B2CL
T, S = Document.Type, Document.Status
MONEY = DecimalField(max_digits=14, decimal_places=2)


def issued(doc_type, start, end):
    return (Document.objects.filter(doc_type=doc_type, date__gte=start, date__lte=end)
            .exclude(status__in=[S.DRAFT, S.CANCELLED]))


def month_bounds(period: str):
    """'2026-11' -> (1 Nov 2026, 30 Nov 2026)."""
    year, month = (int(x) for x in period.split("-"))
    start = datetime.date(year, month, 1)
    end = (datetime.date(year + (month == 12), month % 12 + 1, 1) - datetime.timedelta(days=1))
    return start, end


def _r(value):
    return (value or ZERO).quantize(Decimal("0.01"))


def _rate_rows(docs):
    """{document_id: [(rate, taxable, igst, cgst, sgst), ...]} summed per GST rate."""
    rows = defaultdict(list)
    qs = (Line.objects.filter(document__in=docs).values("document_id", "gst_rate")
          .annotate(t=Sum("taxable"), i=Sum("igst"), c=Sum("cgst"), s=Sum("sgst")).order_by("document_id", "gst_rate"))
    for r in qs:
        rows[r["document_id"]].append((r["gst_rate"], _r(r["t"]), _r(r["i"]), _r(r["c"]), _r(r["s"])))
    return rows


def is_b2cl(doc):
    invoice = doc.original_invoice if doc.doc_type == T.CREDIT_NOTE else doc
    return bool(invoice and not invoice.party_gstin and invoice.is_interstate and invoice.total > B2CL_LIMIT)


# --------------------------------------------------------------------------- sales register

def sales_register(start, end):
    docs = (Document.objects.filter(doc_type__in=[T.INVOICE, T.CREDIT_NOTE], date__gte=start, date__lte=end)
            .exclude(status__in=[S.DRAFT, S.CANCELLED]).select_related("original_invoice").order_by("date", "number"))
    rows, totals = [], dict(taxable=ZERO, cgst=ZERO, sgst=ZERO, igst=ZERO, round_off=ZERO, total=ZERO)
    for d in docs:
        sign = -1 if d.doc_type == T.CREDIT_NOTE else 1
        vals = {k: sign * getattr(d, k) for k in totals}
        for k in totals:
            totals[k] += vals[k]
        rows.append({"doc": d, **vals})
    return rows, totals


# --------------------------------------------------------------------------- GSTR-1

@dataclass
class Gstr1:
    start: datetime.date
    end: datetime.date
    b2b: list = field(default_factory=list)
    b2cl: list = field(default_factory=list)
    b2cs: list = field(default_factory=list)
    cdnr: list = field(default_factory=list)
    cdnur: list = field(default_factory=list)
    nil: dict = field(default_factory=dict)
    hsn: list = field(default_factory=list)
    docs: list = field(default_factory=list)

    def taxable_total(self):
        """Net taxable value across every table: must equal the sales register."""
        plus = sum((r["taxable"] for r in self.b2b + self.b2cl + self.b2cs), ZERO)
        minus = sum((r["taxable"] for r in self.cdnr + self.cdnur), ZERO)
        return plus - minus + sum(self.nil.values(), ZERO)


def gstr1(start, end) -> Gstr1:
    report = Gstr1(start, end)
    invoices = list(issued(T.INVOICE, start, end).order_by("date", "number"))
    notes = list(issued(T.CREDIT_NOTE, start, end).select_related("original_invoice").order_by("date", "number"))
    rates = _rate_rows([d.pk for d in invoices + notes])
    b2cs = OrderedDict()
    nil = defaultdict(lambda: ZERO)

    def doc_rows(d, extra):
        out = []
        for rate, taxable, igst, cgst, sgst in rates.get(d.pk, []):
            if not d.tax_applicable or rate == 0:
                key = ("inter" if d.is_interstate else "intra") + ("_reg" if d.party_gstin else "_unreg")
                nil[key] += -taxable if d.doc_type == T.CREDIT_NOTE else taxable
                continue
            out.append({**extra, "doc": d, "number": d.number, "date": d.date, "value": d.total, "pos": d.place_of_supply,
                        "pos_name": name_of(d.place_of_supply), "reverse_charge": "Y" if d.reverse_charge else "N",
                        "rate": rate, "taxable": taxable, "igst": igst, "cgst": cgst, "sgst": sgst})
        return out

    def add_b2cs(d, sign):
        for rate, taxable, igst, cgst, sgst in rates.get(d.pk, []):
            if not d.tax_applicable or rate == 0:
                continue
            key = (d.place_of_supply, rate)
            row = b2cs.setdefault(key, {"pos": key[0], "pos_name": name_of(key[0]), "rate": rate, "supply": "INTER" if d.is_interstate else "INTRA",
                                        "taxable": ZERO, "igst": ZERO, "cgst": ZERO, "sgst": ZERO})
            for k, v in (("taxable", taxable), ("igst", igst), ("cgst", cgst), ("sgst", sgst)):
                row[k] += sign * v

    for d in invoices:
        if d.party_gstin:
            report.b2b += doc_rows(d, {"gstin": d.party_gstin, "name": d.party_name})
        elif is_b2cl(d):
            report.b2cl += doc_rows(d, {"name": d.party_name})
        else:
            add_b2cs(d, 1)
            doc_rows(d, {})  # only to collect nil-rated lines
    for d in notes:
        original = {"original_number": d.original_invoice.number if d.original_invoice else "",
                    "original_date": d.original_invoice.date if d.original_invoice else None}
        if d.party_gstin:
            report.cdnr += doc_rows(d, {"gstin": d.party_gstin, "name": d.party_name, **original})
        elif is_b2cl(d):
            report.cdnur += doc_rows(d, {"name": d.party_name, "type": "B2CL", **original})
        else:
            add_b2cs(d, -1)
            doc_rows(d, {})
    report.b2cs = list(b2cs.values())
    report.nil = dict(nil)
    report.hsn = hsn_summary(start, end)
    report.docs = document_summary(start, end)
    return report


def hsn_summary(start, end):
    """Per SAC/HSN and rate: invoices minus credit notes."""
    rows = OrderedDict()
    for doc_type, sign in ((T.INVOICE, 1), (T.CREDIT_NOTE, -1)):
        qs = (Line.objects.filter(document__in=issued(doc_type, start, end)).values("sac_hsn", "gst_rate", "unit")
              .annotate(q=Sum("qty"), t=Sum("taxable"), i=Sum("igst"), c=Sum("cgst"), s=Sum("sgst"), v=Sum("total"))
              .order_by("sac_hsn", "gst_rate"))
        for r in qs:
            key = (r["sac_hsn"] or "-", r["gst_rate"])
            row = rows.setdefault(key, {"code": key[0], "rate": key[1], "uqc": "NA" if key[0].startswith("99") else "OTH",
                                        "qty": Decimal("0"), "value": ZERO, "taxable": ZERO, "igst": ZERO, "cgst": ZERO, "sgst": ZERO})
            row["qty"] += sign * (r["q"] or 0)
            for k, src in (("value", "v"), ("taxable", "t"), ("igst", "i"), ("cgst", "c"), ("sgst", "s")):
                row[k] += sign * _r(r[src])
    return list(rows.values())


def document_summary(start, end):
    """GSTR-1 table 13: number ranges issued in the period, with cancelled count."""
    out = []
    for doc_type, label in ((T.INVOICE, "Invoices for outward supply"), (T.CREDIT_NOTE, "Credit notes")):
        qs = Document.objects.filter(doc_type=doc_type, date__gte=start, date__lte=end, number__isnull=False).order_by("number")
        numbers = list(qs.values_list("number", flat=True))
        if not numbers:
            continue
        cancelled = qs.filter(status=S.CANCELLED).count()
        out.append({"label": label, "from": numbers[0], "to": numbers[-1], "total": len(numbers), "cancelled": cancelled,
                    "net": len(numbers) - cancelled})
    return out


def _gstn_date(day):
    return day.strftime("%d-%m-%Y") if day else ""


def _itm(rows):
    return [{"num": n, "itm_det": {"rt": float(r["rate"]), "txval": float(r["taxable"]), "iamt": float(r["igst"]),
                                   "camt": float(r["cgst"]), "samt": float(r["sgst"]), "csamt": 0}} for n, r in enumerate(rows, 1)]


def _group_docs(rows):
    grouped = OrderedDict()
    for r in rows:
        grouped.setdefault(r["doc"].pk, []).append(r)
    return grouped.values()


def gstr1_json(report: Gstr1) -> dict:
    """GSTR-1 in the GSTN offline-tool layout. Import it into the offline tool and validate before filing."""
    company = CompanyProfile.get()
    data = {"gstin": company.gstin, "fp": report.start.strftime("%m%Y"), "b2b": [], "b2cl": [], "b2cs": [], "cdnr": [], "cdnur": []}
    by_ctin = OrderedDict()
    for rows in _group_docs(report.b2b):
        r = rows[0]
        by_ctin.setdefault(r["gstin"], []).append({"inum": r["number"], "idt": _gstn_date(r["date"]), "val": float(r["value"]),
                                                   "pos": r["pos"], "rchrg": r["reverse_charge"], "inv_typ": "R", "itms": _itm(rows)})
    data["b2b"] = [{"ctin": k, "inv": v} for k, v in by_ctin.items()]
    by_pos = OrderedDict()
    for rows in _group_docs(report.b2cl):
        r = rows[0]
        by_pos.setdefault(r["pos"], []).append({"inum": r["number"], "idt": _gstn_date(r["date"]), "val": float(r["value"]), "itms": _itm(rows)})
    data["b2cl"] = [{"pos": k, "inv": v} for k, v in by_pos.items()]
    data["b2cs"] = [{"sply_ty": r["supply"], "pos": r["pos"], "typ": "OE", "rt": float(r["rate"]), "txval": float(r["taxable"]),
                     "iamt": float(r["igst"]), "camt": float(r["cgst"]), "samt": float(r["sgst"]), "csamt": 0} for r in report.b2cs]
    by_ctin = OrderedDict()
    for rows in _group_docs(report.cdnr):
        r = rows[0]
        by_ctin.setdefault(r["gstin"], []).append({"ntty": "C", "nt_num": r["number"], "nt_dt": _gstn_date(r["date"]), "val": float(r["value"]),
                                                   "pos": r["pos"], "rchrg": r["reverse_charge"], "inv_typ": "R", "itms": _itm(rows)})
    data["cdnr"] = [{"ctin": k, "nt": v} for k, v in by_ctin.items()]
    for rows in _group_docs(report.cdnur):
        r = rows[0]
        data["cdnur"].append({"typ": "B2CL", "ntty": "C", "nt_num": r["number"], "nt_dt": _gstn_date(r["date"]), "val": float(r["value"]),
                              "pos": r["pos"], "itms": _itm(rows)})
    data["hsn"] = {"data": [{"num": n, "hsn_sc": r["code"], "uqc": r["uqc"], "qty": float(r["qty"]), "rt": float(r["rate"]),
                             "txval": float(r["taxable"]), "iamt": float(r["igst"]), "camt": float(r["cgst"]), "samt": float(r["sgst"]), "csamt": 0}
                            for n, r in enumerate(report.hsn, 1)]}
    nature = {"Invoices for outward supply": 1, "Credit notes": 5}
    data["doc_issue"] = {"doc_det": [{"doc_num": nature[d["label"]], "docs": [{"num": 1, "from": d["from"], "to": d["to"], "totnum": d["total"],
                                                                                 "cancel": d["cancelled"], "net_issue": d["net"]}]} for d in report.docs]}
    nil = report.nil
    if nil:
        data["nil"] = {"inv": [{"sply_ty": k, "nil_amt": float(nil.get(src, ZERO)), "expt_amt": 0, "ngsup_amt": 0}
                               for k, src in (("INTRB2B", "inter_reg"), ("INTRAB2B", "intra_reg"), ("INTRB2C", "inter_unreg"), ("INTRAB2C", "intra_unreg"))]}
    return {k: v for k, v in data.items() if v}


# --------------------------------------------------------------------------- GSTR-3B

def gstr3b(start, end):
    """3.1(a) taxable outward supplies, 3.1(c) nil-rated, 3.2 inter-state supplies to unregistered persons by state."""
    out = {"taxable": ZERO, "igst": ZERO, "cgst": ZERO, "sgst": ZERO}
    nil = ZERO
    unreg = OrderedDict()
    for doc_type, sign in ((T.INVOICE, 1), (T.CREDIT_NOTE, -1)):
        lines = Line.objects.filter(document__in=issued(doc_type, start, end)).select_related("document")
        for line in lines:
            d = line.document
            if not d.tax_applicable or line.gst_rate == 0:
                nil += sign * line.taxable
                continue
            out["taxable"] += sign * line.taxable
            out["igst"] += sign * line.igst
            out["cgst"] += sign * line.cgst
            out["sgst"] += sign * line.sgst
            if d.is_interstate and not d.party_gstin:
                row = unreg.setdefault(d.place_of_supply, {"pos": d.place_of_supply, "pos_name": name_of(d.place_of_supply), "taxable": ZERO, "igst": ZERO})
                row["taxable"] += sign * line.taxable
                row["igst"] += sign * line.igst
    return {"outward": out, "nil": nil, "unregistered": list(unreg.values())}


# --------------------------------------------------------------------------- outstanding and ageing

BUCKETS = [("not_due", "Not due"), ("d30", "1–30 days"), ("d60", "31–60 days"), ("d90", "61–90 days"), ("d90p", "Over 90 days")]


def bucket_of(days_overdue):
    if days_overdue <= 0:
        return "not_due"
    if days_overdue <= 30:
        return "d30"
    if days_overdue <= 60:
        return "d60"
    if days_overdue <= 90:
        return "d90"
    return "d90p"


def ageing(as_of):
    """Open invoices by customer, bucketed by days past the due date."""
    invoices = (Document.objects.filter(doc_type=T.INVOICE, status__in=[S.ISSUED, S.PARTLY_PAID], balance_due__gt=0)
                .select_related("customer").order_by("party_name", "date"))
    parties = OrderedDict()
    totals = {k: ZERO for k, _ in BUCKETS} | {"total": ZERO}
    for inv in invoices:
        due = inv.due_date or inv.date
        days = (as_of - due).days
        key = bucket_of(days)
        row = parties.setdefault(inv.customer_id, {"party": inv.customer, "name": inv.party_name, "invoices": [],
                                                   **{k: ZERO for k, _ in BUCKETS}, "total": ZERO})
        row[key] += inv.balance_due
        row["total"] += inv.balance_due
        totals[key] += inv.balance_due
        totals["total"] += inv.balance_due
        row["invoices"].append({"doc": inv, "days": max(days, 0), "bucket": key})
    return list(parties.values()), totals


# --------------------------------------------------------------------------- ledgers

PARTY_KINDS = [Account.Kind.DEBTORS, Account.Kind.ADVANCES]


def _dc(qs):
    t = qs.aggregate(d=Coalesce(Sum("debit"), Value(ZERO), output_field=MONEY), c=Coalesce(Sum("credit"), Value(ZERO), output_field=MONEY))
    return t["d"], t["c"]


def party_ledger(party, start, end):
    """Customer statement: opening balance, every debtors/advance entry in the period, running balance."""
    base = Entry.objects.filter(party=party, account__kind__in=PARTY_KINDS)
    d, c = _dc(base.filter(voucher__date__lt=start))
    opening = d - c
    balance = opening
    rows = []
    for e in base.filter(voucher__date__gte=start, voucher__date__lte=end).select_related("voucher", "account"):
        balance += e.debit - e.credit
        rows.append({"entry": e, "date": e.voucher.date, "type": e.voucher.get_voucher_type_display(), "reference": e.voucher.reference,
                     "narration": e.voucher.narration, "account": e.account.name, "debit": e.debit, "credit": e.credit, "balance": balance})
    d, c = _dc(base.filter(voucher__date__gte=start, voucher__date__lte=end))
    return {"opening": opening, "rows": rows, "debit": d, "credit": c, "closing": balance}


def day_book(start, end):
    return (Voucher.objects.filter(date__gte=start, date__lte=end).prefetch_related("entries__account", "entries__party")
            .order_by("date", "created_at"))


def trial_balance(upto):
    from apps.ledger.services import debit_credit_by_account
    rows, total_d, total_c = [], ZERO, ZERO
    totals = debit_credit_by_account(upto=upto)
    for account in Account.objects.filter(is_deleted=False).order_by("code"):
        d, c = totals.get(account.pk, (ZERO, ZERO))
        net = d - c
        if not d and not c:
            continue
        dr, cr = (net, ZERO) if net >= 0 else (ZERO, -net)
        total_d += dr
        total_c += cr
        rows.append({"account": account, "debit": dr, "credit": cr})
    return rows, total_d, total_c


# --------------------------------------------------------------------------- profit and loss, balance sheet (PLAN §13.4)
#
# Both come only from ledger entries, so a cancellation counts on the date its reversal was posted.

PL_SECTIONS = [
    ("income", "Income from testing and services", Account.Group.INCOME, lambda a: a.kind in (Account.Kind.INCOME,)),
    ("other_income", "Other income", Account.Group.INCOME, lambda a: a.kind != Account.Kind.INCOME),
    ("direct", "Purchases (lab materials)", Account.Group.EXPENSE, lambda a: a.kind == Account.Kind.PURCHASES),
    ("expenses", "Expenses", Account.Group.EXPENSE, lambda a: a.kind != Account.Kind.PURCHASES),
]


def _account_nets(groups, *, start=None, end):
    """{account: debit - credit} for accounts in these groups with entries in the window."""
    qs = Entry.objects.filter(account__group__in=groups, voucher__date__lte=end)
    if start is not None:
        qs = qs.filter(voucher__date__gte=start)
    totals = qs.values("account").annotate(d=Coalesce(Sum("debit"), Value(ZERO), output_field=MONEY),
                                           c=Coalesce(Sum("credit"), Value(ZERO), output_field=MONEY))
    accounts = {a.pk: a for a in Account.objects.filter(pk__in=[t["account"] for t in totals])}
    return {accounts[t["account"]]: t["d"] - t["c"] for t in totals if t["d"] != t["c"]}


def profit_and_loss(start, end):
    nets = _account_nets([Account.Group.INCOME, Account.Group.EXPENSE], start=start, end=end)
    sections = []
    for key, title, group, belongs in PL_SECTIONS:
        sign = -1 if group == Account.Group.INCOME else 1   # show income as a positive figure
        rows = sorted(({"account": a, "amount": sign * net} for a, net in nets.items() if a.group == group and belongs(a)),
                      key=lambda r: r["account"].code)
        sections.append({"key": key, "title": title, "rows": rows, "total": sum((r["amount"] for r in rows), ZERO)})
    by = {s["key"]: s["total"] for s in sections}
    income = by["income"] + by["other_income"]
    gross = by["income"] - by["direct"]
    net = income - by["direct"] - by["expenses"]
    return {"sections": sections, "income": income, "gross_profit": gross, "net_profit": net,
            "costs": by["direct"] + by["expenses"], "margin": (net * 100 / income).quantize(Decimal("0.1")) if income else None}


def balance_sheet(as_of):
    """Assets = liabilities + capital, where capital includes profit to date. Contra balances (overdraft, advance
    paid to a supplier sitting in creditors) stay in their own group as negative figures, so totals always tie."""
    nets = _account_nets([Account.Group.ASSET, Account.Group.LIABILITY, Account.Group.EQUITY], end=as_of)
    pl = _account_nets([Account.Group.INCOME, Account.Group.EXPENSE], end=as_of)
    profit = -sum(pl.values(), ZERO)

    def rows(group, sign):
        out = sorted(({"account": a, "amount": sign * n} for a, n in nets.items() if a.group == group), key=lambda r: r["account"].code)
        return out, sum((r["amount"] for r in out), ZERO)

    assets, total_assets = rows(Account.Group.ASSET, 1)
    liabilities, total_liabilities = rows(Account.Group.LIABILITY, -1)
    capital, total_capital = rows(Account.Group.EQUITY, -1)
    total_capital += profit
    return {"assets": assets, "total_assets": total_assets, "liabilities": liabilities, "total_liabilities": total_liabilities,
            "capital": capital, "profit": profit, "total_capital": total_capital,
            "total_right": total_liabilities + total_capital, "balanced": total_assets == total_liabilities + total_capital}


def purchase_register(start, end):
    from apps.purchases.models import Bill
    bills = (Bill.objects.filter(date__range=(start, end)).exclude(status__in=[Bill.Status.DRAFT, Bill.Status.CANCELLED])
             .select_related("supplier").order_by("date", "number"))
    rows, totals = [], {k: ZERO for k in ("taxable", "cgst", "sgst", "igst", "total")}
    for bill in bills:
        sign = -1 if bill.doc_type == Bill.Type.RETURN else 1
        row = {"bill": bill, **{k: sign * getattr(bill, k) for k in totals}}
        rows.append(row)
        for k in totals:
            totals[k] += row[k]
    return rows, totals


def gstr3b_inward(start, end):
    """3.1(d) inward supplies liable to reverse charge and table 4 ITC (purchases and expenses)."""
    from apps.purchases.models import Bill
    from apps.purchases.services import itc_summary
    rcm = {k: ZERO for k in ("taxable", "igst", "cgst", "sgst")}
    bills = Bill.objects.filter(date__range=(start, end), reverse_charge=True).exclude(status__in=[Bill.Status.DRAFT, Bill.Status.CANCELLED])
    for bill in bills:
        sign = -1 if bill.doc_type == Bill.Type.RETURN else 1
        for k in rcm:
            rcm[k] += sign * getattr(bill, k)
    itc = itc_summary(start, end)
    other = {"igst": itc["igst"], "cgst": itc["cgst"], "sgst": itc["sgst"]}
    reverse = {"igst": itc["rcm_igst"], "cgst": itc["rcm_cgst"], "sgst": itc["rcm_sgst"]}
    net = {k: other[k] + reverse[k] for k in other}
    return {"rcm": rcm, "itc_rcm": reverse, "itc_other": other, "itc_net": net}
