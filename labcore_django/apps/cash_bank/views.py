"""Cash and bank screens. Business rules live in services.py."""
import datetime
import uuid
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.exports import xlsx_response
from apps.ledger.models import Account
from apps.parties.models import Party

from . import services
from .forms import AccountForm, CancelForm, TransferForm
from .models import ChequeStatus, OpeningBalance, Transfer
from .services import CashBankError

ZERO = Decimal("0.00")


def _ctx(**extra):
    return {"active_module": "cash_bank", **extra}


def _date(value, default):
    try:
        return datetime.date.fromisoformat(value) if value else default
    except ValueError:
        return default


@permission_required("ledger.view_account", raise_exception=True)
def dashboard(request):
    form = AccountForm(request.POST or None)
    if request.method == "POST":
        if not request.user.has_perm("ledger.add_account"):
            raise PermissionDenied
        if form.is_valid():
            cd = form.cleaned_data
            try:
                account = services.add_account(cd["kind"], cd["name"], bank_name=cd["bank_name"], account_number=cd["account_number"],
                                               ifsc=cd["ifsc"], user=request.user)
                messages.success(request, f"“{account.name}” added. Set its opening balance under Opening balances.")
                return redirect("cash_bank:index")
            except CashBankError as error:
                form.add_error(None, str(error))
    rows = services.balances()
    cash = sum((b for a, b in rows if a.kind == Account.Kind.CASH), ZERO)
    bank = sum((b for a, b in rows if a.kind == Account.Kind.BANK), ZERO)
    pending = [c for c in services.cheques(status="pending")]
    return render(request, "cash_bank/dashboard.html", _ctx(
        page_title="Cash & bank", rows=rows, cash=cash, bank=bank, total=cash + bank, form=form, movements=services.recent_movements(),
        pending_in=sum((c.amount for c in pending if c.source == "receipt"), ZERO),
        pending_out=sum((c.amount for c in pending if c.source != "receipt"), ZERO), pending_count=len(pending),
    ))


@permission_required("ledger.view_account", raise_exception=True)
def statement(request, pk):
    account = get_object_or_404(Account, pk=pk, kind__in=services.MONEY_KINDS)
    start_default, end_default = services.default_period()
    start, end = _date(request.GET.get("from"), start_default), _date(request.GET.get("to"), end_default)
    data = services.statement(account, start, end)
    if request.GET.get("export") == "xlsx":
        rows = [[start, "Opening balance", "", "", "", data["opening"]]]
        for r in data["rows"]:
            e = r["entry"]
            rows.append([e.voucher.date, e.voucher.get_voucher_type_display(), e.voucher.reference, e.debit or "", e.credit or "", r["balance"]])
        return xlsx_response(f"statement-{account.code}", ["Date", "Entry", "Reference", "In", "Out", "Balance"], rows)
    return render(request, "cash_bank/statement.html", _ctx(page_title=account.name, account=account, start=start, end=end, **data))


@permission_required("cash_bank.view_transfer", raise_exception=True)
def transfers(request):
    form = TransferForm(request.POST or None)
    if request.method == "POST":
        if not request.user.has_perm("cash_bank.add_transfer"):
            raise PermissionDenied
        if form.is_valid():
            cd = form.cleaned_data
            try:
                item = services.transfer(date=cd["date"], from_account=cd["from_account"], to_account=cd["to_account"], amount=cd["amount"],
                                         reference=cd["reference"], notes=cd["notes"], user=request.user)
                messages.success(request, f"{item.kind_label} {item.number}: ₹{item.amount} moved.")
                return redirect("cash_bank:transfers")
            except CashBankError as error:
                form.add_error(None, str(error))
    items = Transfer.objects.select_related("from_account", "to_account").order_by("-date", "-created_at")[:200]
    return render(request, "cash_bank/transfers.html", _ctx(page_title="Transfers", form=form, items=items, cancel_form=CancelForm(), tab="transfers"))


@require_POST
@permission_required("cash_bank.cancel_transfer", raise_exception=True)
def transfer_cancel(request, pk):
    item = get_object_or_404(Transfer, pk=pk)
    form = CancelForm(request.POST)
    try:
        if not form.is_valid():
            raise CashBankError("Give a reason for cancelling.")
        services.cancel_transfer(item, form.cleaned_data["reason"], request.user)
        messages.success(request, f"{item.number} cancelled and reversed.")
    except CashBankError as error:
        messages.error(request, str(error))
    return redirect("cash_bank:transfers")


def _amount(raw):
    try:
        return Decimal((raw or "0").replace(",", "").strip() or "0")
    except InvalidOperation:
        raise CashBankError(f"“{raw}” is not an amount.")


@permission_required("cash_bank.view_openingbalance", raise_exception=True)
def openings(request):
    can_set = request.user.has_perm("cash_bank.set_opening")
    if request.method == "POST":
        if not can_set:
            raise PermissionDenied
        date = _date(request.POST.get("date"), None)
        if date is None:
            messages.error(request, "Choose the date your books start.")
            return redirect("cash_bank:openings")
        try:
            target = request.POST.get("target", "")
            kind, _, pk = target.partition(":")
            side = request.POST.get("side", OpeningBalance.Side.DEBIT)
            if side not in OpeningBalance.Side.values:
                raise CashBankError("Choose a side.")
            amount = _amount(request.POST.get("amount"))
            if kind == "account":
                account = get_object_or_404(Account, pk=uuid.UUID(pk), kind__in=services.MONEY_KINDS)
                services.set_opening(date=date, amount=amount, side=side, account=account, user=request.user)
                label = account.name
            elif kind == "party":
                party = get_object_or_404(Party, pk=uuid.UUID(pk))
                services.set_opening(date=date, amount=amount, side=side, party=party, user=request.user)
                label = party.party_name
            else:
                raise Http404
            messages.success(request, f"Opening balance for {label} saved." if amount else f"Opening balance for {label} removed.")
        except (CashBankError, ValueError) as error:
            messages.error(request, str(error))
        return redirect("cash_bank:openings")
    accounts = [(a, services.current_opening(account=a)) for a in services.money_accounts()]
    fy = services.FinancialYear.for_date(timezone.localdate())
    return render(request, "cash_bank/openings.html", _ctx(
        page_title="Opening balances", accounts=accounts, parties=services.suggested_party_openings(), can_set=can_set,
        start_date=fy.start_date, tab="openings",
        other_posted=OpeningBalance.objects.filter(is_current=True, party__isnull=False).exclude(party__opening_balance__gt=0).select_related("party"),
    ))


@permission_required("cash_bank.view_chequestatus", raise_exception=True)
def cheques(request):
    status = request.GET.get("status", "pending")
    if request.method == "POST":
        if not request.user.has_perm("cash_bank.change_chequestatus"):
            raise PermissionDenied
        try:
            new = request.POST.get("status", "")
            if new == ChequeStatus.Status.BOUNCED and not request.POST.get("confirm"):
                raise CashBankError("Tick the box to confirm the bounce.")
            services.mark_cheque(request.POST.get("source", ""), uuid.UUID(request.POST.get("id", "")), new, user=request.user,
                                 cleared_on=_date(request.POST.get("cleared_on"), None), note=request.POST.get("note", ""))
            messages.success(request, {"cleared": "Cheque marked cleared.", "bounced": "Cheque marked bounced; the entry was cancelled and reversed.",
                                       "pending": "Cheque set back to not cleared."}.get(new, "Saved."))
        except (CashBankError, ValueError) as error:
            messages.error(request, str(error))
        return redirect(f"{request.path}?status={status}")
    items = services.cheques(status="" if status == "all" else status)
    return render(request, "cash_bank/cheques.html", _ctx(page_title="Cheques", items=items, status=status, tab="cheques",
                                                          statuses=[("pending", "Not yet cleared"), ("cleared", "Cleared"), ("bounced", "Bounced"),
                                                                    ("cancelled", "Cancelled"), ("all", "All")],
                                                          today=timezone.localdate()))
