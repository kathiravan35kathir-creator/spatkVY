"""Tax calculation for one document. The only place GST amounts are computed.

Rules (PLAN.md §12.5):
  1. Line value = qty × rate − line discount (percent first, then rupees).
  2. A bill-level discount is spread over the lines in proportion to their value, before tax;
     the shares add up to the bill discount exactly (largest remainder).
  3. Tax-inclusive rates: taxable = value ÷ (1 + rate/100).
  4. Same state → CGST = SGST = taxable × rate/2 each; other state → IGST = taxable × rate.
     Each tax is rounded per line to 2 decimals, half up.
  5. The document total is rounded to the nearest rupee; the difference is a separate round-off.
  6. When tax does not apply (bill of supply), taxes are zero.
"""
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

PAISE = Decimal("0.01")
RUPEE = Decimal("1")
ZERO = Decimal("0.00")
HUNDRED = Decimal("100")


class TaxError(ValueError):
    pass


def money(value) -> Decimal:
    return Decimal(value).quantize(PAISE, rounding=ROUND_HALF_UP)


def D(value) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    return value if isinstance(value, Decimal) else Decimal(str(value))


@dataclass
class LineIn:
    qty: Decimal
    rate: Decimal
    gst_rate: Decimal
    discount_pct: Decimal = Decimal("0")
    discount_amount: Decimal = Decimal("0")

    def __post_init__(self):
        self.qty, self.rate, self.gst_rate = D(self.qty), D(self.rate), D(self.gst_rate)
        self.discount_pct, self.discount_amount = D(self.discount_pct), D(self.discount_amount)


@dataclass
class LineOut:
    gross: Decimal            # qty × rate (as entered: inclusive or exclusive)
    line_discount: Decimal
    bill_discount: Decimal    # this line's share of the bill discount
    taxable: Decimal
    gst_rate: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal

    @property
    def tax(self):
        return self.cgst + self.sgst + self.igst

    @property
    def total(self):
        return self.taxable + self.tax


@dataclass
class Result:
    interstate: bool
    lines: list = field(default_factory=list)
    subtotal: Decimal = ZERO
    line_discount: Decimal = ZERO
    bill_discount: Decimal = ZERO
    taxable: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    igst: Decimal = ZERO
    before_round: Decimal = ZERO
    round_off: Decimal = ZERO
    total: Decimal = ZERO

    @property
    def tax(self):
        return self.cgst + self.sgst + self.igst

    def rate_summary(self):
        """[(gst_rate, taxable, cgst, sgst, igst)] grouped by rate, for the invoice tax table."""
        rows = {}
        for line in self.lines:
            row = rows.setdefault(line.gst_rate, [ZERO, ZERO, ZERO, ZERO])
            row[0] += line.taxable
            row[1] += line.cgst
            row[2] += line.sgst
            row[3] += line.igst
        return [(rate, *values) for rate, values in sorted(rows.items())]


def is_interstate(supplier_state: str, place_of_supply: str) -> bool:
    if not supplier_state or not place_of_supply:
        raise TaxError("Both the company state and the place of supply are needed to work out GST.")
    return supplier_state != place_of_supply


def place_of_supply(supplier_state: str, recipient_gstin: str = "", recipient_state: str = "") -> str:
    """Services to a recipient (IGST Act s.12(2)): registered → GSTIN state; else address state; else supplier."""
    from .gstin import state_of
    return state_of(recipient_gstin) or recipient_state or supplier_state


def _split_bill_discount(values, bill_discount):
    """Spread bill_discount over values pro rata, to the paisa, summing exactly (largest remainder)."""
    total = sum(values)
    if bill_discount == 0 or total == 0:
        return [ZERO for _ in values]
    if bill_discount < 0 or bill_discount > total:
        raise TaxError("The bill discount cannot be negative or more than the bill value.")
    paise = int((bill_discount * 100).to_integral_value())
    raw = [(v * paise) / total for v in values]
    floors = [int(r) for r in raw]
    left = paise - sum(floors)
    order = sorted(range(len(values)), key=lambda i: (raw[i] - floors[i], values[i]), reverse=True)
    for i in order[:left]:
        floors[i] += 1
    return [Decimal(f) / 100 for f in floors]


def compute(lines, *, interstate: bool, inclusive: bool = False, bill_discount=0, tax_applicable: bool = True,
            round_to_rupee: bool = True) -> Result:
    lines = [line if isinstance(line, LineIn) else LineIn(**line) for line in lines]
    bill_discount = money(D(bill_discount))
    result = Result(interstate=interstate)
    values = []
    for line in lines:
        if line.qty < 0 or line.rate < 0:
            raise TaxError("Quantity and rate cannot be negative.")
        if not (0 <= line.discount_pct <= 100):
            raise TaxError("Discount percent must be between 0 and 100.")
        if line.gst_rate < 0 or line.gst_rate > 100:
            raise TaxError("GST rate must be between 0 and 100.")
        gross = money(line.qty * line.rate)
        discount = money(gross * line.discount_pct / HUNDRED) + money(line.discount_amount)
        if discount > gross:
            raise TaxError("A line discount cannot be more than the line value.")
        values.append((gross, discount, gross - discount))
    shares = _split_bill_discount([v[2] for v in values], bill_discount)

    for line, (gross, discount, value), share in zip(lines, values, shares):
        rate = line.gst_rate if tax_applicable else Decimal("0")
        net = value - share
        taxable = money(net / (1 + rate / HUNDRED)) if inclusive and rate else net
        if interstate:
            cgst = sgst = ZERO
            igst = money(taxable * rate / HUNDRED)
        else:
            cgst = sgst = money(taxable * rate / 2 / HUNDRED)
            igst = ZERO
        out = LineOut(gross, discount, share, taxable, rate, cgst, sgst, igst)
        result.lines.append(out)
        result.subtotal += gross
        result.line_discount += discount
        result.taxable += taxable
        result.cgst += cgst
        result.sgst += sgst
        result.igst += igst
    result.bill_discount = sum(shares, ZERO)
    result.before_round = result.taxable + result.tax
    result.total = result.before_round.quantize(RUPEE, rounding=ROUND_HALF_UP) if round_to_rupee else result.before_round
    result.total = money(result.total)
    result.round_off = result.total - result.before_round
    return result
