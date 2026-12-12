"""Expenses and other income screens. Business rules live in services.py."""
import uuid
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db.models import Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import ListView

from apps.billing.views import script_json
from apps.core.exports import ExcelExportMixin
from apps.ledger.models import Account

from . import services
from .forms import CancelForm, CategoryForm, ExpenseForm
from .models import Category, Expense
from .services import ExpenseError

K = Category.Kind
SLUGS = {"expenses": K.EXPENSE, "income": K.INCOME}
ZERO = Decimal("0.00")


def _kind(slug):
    if slug not in SLUGS:
        raise Http404
    return SLUGS[slug]


class ExpenseListView(PermissionRequiredMixin, ExcelExportMixin, ListView):
    permission_required = "expenses.view_expense"
    template_name = "expenses/list.html"
    context_object_name = "entries"
    paginate_by = 40
    export_headers = ["Number", "Date", "Category", "Paid to / from", "Description", "Bill no.", "Taxable", "CGST", "SGST", "IGST",
                      "ITC", "Total", "Mode", "Account", "Status"]

    def dispatch(self, request, *args, **kwargs):
        self.kind = _kind(kwargs.get("slug", "expenses"))
        self.export_filename = kwargs.get("slug", "expenses")
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        qs = Expense.objects.filter(kind=self.kind).select_related("category", "account").order_by("-date", "-created_at")
        g = self.request.GET
        if g.get("q", "").strip():
            q = g["q"].strip()
            qs = qs.filter(Q(number__icontains=q) | Q(payee_name__icontains=q) | Q(description__icontains=q) | Q(bill_no__icontains=q))
        if g.get("category"):
            try:
                qs = qs.filter(category_id=uuid.UUID(g["category"]))
            except ValueError:
                pass
        if g.get("from"):
            qs = qs.filter(date__gte=g["from"])
        if g.get("to"):
            qs = qs.filter(date__lte=g["to"])
        if g.get("status"):
            qs = qs.filter(status=g["status"])
        return qs

    def export_rows(self, queryset):
        for e in queryset:
            yield [e.number, e.date, e.category.name, e.payee_name, e.description, e.bill_no, e.taxable, e.cgst, e.sgst, e.igst, e.itc,
                   e.total, e.get_mode_display(), e.account.name, e.get_status_display()]

    def get_context_data(self, **kwargs):
        today = timezone.localdate()
        month_start = today.replace(day=1)
        data = super().get_context_data(**kwargs)
        posted = self.get_queryset().filter(status=Expense.Status.POSTED)
        return {**data, "active_module": "expenses", "kind": self.kind, "slug": self.kwargs.get("slug", "expenses"),
                "page_title": "Expenses" if self.kind == K.EXPENSE else "Other income",
                "categories": Category.objects.filter(kind=self.kind), "view_total": posted.aggregate(s=Sum("total"))["s"] or ZERO,
                "month_total": Expense.objects.filter(kind=self.kind, status=Expense.Status.POSTED, date__gte=month_start).aggregate(s=Sum("total"))["s"] or ZERO,
                "month_rows": services.by_category(self.kind, month_start, today), "statuses": Expense.Status.choices}


@permission_required("expenses.add_expense", raise_exception=True)
def entry_new(request, slug):
    kind = _kind(slug)
    initial = {"date": timezone.localdate()}
    cash = services.money_accounts().filter(kind=Account.Kind.CASH).first()
    if cash:
        initial["account"] = cash.pk
    form = ExpenseForm(request.POST or None, kind=kind, initial=initial)
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        try:
            entry = services.record(
                kind, category=cd["category"], date=cd["date"], amount=cd["amount"], account=cd["account"], mode=cd["mode"],
                gst_rate=cd.get("gst_rate") or ZERO, amount_includes_tax=cd.get("amount_includes_tax", False),
                supplier_gstin=cd.get("supplier_gstin", ""), itc_eligible=cd.get("itc_eligible", False), party=cd.get("party"),
                payee_name=cd["payee_name"], description=cd["description"], bill_no=cd.get("bill_no", ""), reference=cd["reference"],
                notes=cd["notes"], user=request.user)
            messages.success(request, f"{entry.get_kind_display()} {entry.number} saved: ₹{entry.total}.")
            if request.POST.get("action") == "another":
                return redirect("expenses:new", slug=slug)
            return redirect(entry.get_absolute_url())
        except ExpenseError as error:
            form.add_error(None, str(error))
    cats = {str(c.pk): {"gst": str(c.default_gst_rate.normalize())} for c in Category.objects.filter(kind=kind, is_active=True)}
    return render(request, "expenses/form.html", {"active_module": "expenses", "form": form, "kind": kind, "slug": slug,
                                                  "page_title": "New expense" if kind == K.EXPENSE else "New other income",
                                                  "category_json": script_json(cats)})


@permission_required("expenses.view_expense", raise_exception=True)
def entry_detail(request, pk):
    entry = get_object_or_404(Expense.objects.select_related("category", "account", "party", "voucher"), pk=pk)
    entries = entry.voucher.entries.select_related("account") if entry.voucher_id else []
    return render(request, "expenses/detail.html", {"active_module": "expenses", "entry": entry, "entries": entries,
                                                    "slug": "expenses" if entry.kind == K.EXPENSE else "income",
                                                    "page_title": str(entry), "cancel_form": CancelForm()})


@require_POST
@permission_required("expenses.cancel_expense", raise_exception=True)
def entry_cancel(request, pk):
    entry = get_object_or_404(Expense, pk=pk)
    form = CancelForm(request.POST)
    try:
        if not form.is_valid():
            raise ExpenseError("Give a reason for cancelling.")
        services.cancel(entry, form.cleaned_data["reason"], request.user)
        messages.success(request, f"{entry.number} cancelled. The number is kept and the books are reversed.")
    except ExpenseError as error:
        messages.error(request, str(error))
    return redirect("expenses:detail", pk=pk)


@permission_required("expenses.view_category", raise_exception=True)
def categories(request):
    form = CategoryForm(request.POST if request.POST.get("form") == "add" else None)
    if request.method == "POST":
        if request.POST.get("form") == "add":
            if not request.user.has_perm("expenses.add_category"):
                raise Http404
            if form.is_valid():
                try:
                    cd = form.cleaned_data
                    services.create_category(cd["kind"], cd["name"], gst_rate=cd["default_gst_rate"], user=request.user)
                    messages.success(request, f"Category “{cd['name']}” added.")
                    return redirect("expenses:categories")
                except ExpenseError as error:
                    form.add_error("name", str(error))
        elif request.POST.get("form") == "toggle":
            if not request.user.has_perm("expenses.change_category"):
                raise Http404
            category = get_object_or_404(Category, pk=request.POST.get("category"))
            category.is_active = not category.is_active
            category.updated_by = request.user
            category.save(update_fields=["is_active", "updated_by", "updated_at"])
            messages.success(request, f"“{category.name}” {'shown again' if category.is_active else 'hidden from new entries'}.")
            return redirect("expenses:categories")
        else:
            raise Http404
    rows = Category.objects.select_related("account").annotate(
        used=Sum("entries__total", filter=Q(entries__status=Expense.Status.POSTED))).order_by("kind", "name")
    return render(request, "expenses/categories.html", {"active_module": "expenses", "page_title": "Expense and income categories",
                                                        "rows": rows, "form": form, "tab": "categories"})
