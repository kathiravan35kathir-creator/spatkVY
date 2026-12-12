"""Excel export used by every list screen (?export=xlsx)."""
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font

from . import audit
from .models import AuditLog

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe(value):
    """Stop spreadsheet formula injection: text starting with = + - @ is stored as plain text."""
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if hasattr(value, "tzinfo") and getattr(value, "tzinfo", None) is not None:
        value = timezone.localtime(value).replace(tzinfo=None)
        return value
    if hasattr(value, "isoformat") and not isinstance(value, str):
        return value
    text = str(value)
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


def xlsx_response(filename: str, headers: list[str], rows, sheet_title="Export") -> HttpResponse:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    count = 0
    for row in rows:
        ws.append([_safe(v) for v in row])
        count += 1
    for column in ws.columns:
        width = max((len(str(c.value)) for c in column if c.value is not None), default=8)
        ws.column_dimensions[column[0].column_letter].width = min(max(width + 2, 10), 50)
    ws.freeze_panes = "A2"
    buffer = BytesIO()
    wb.save(buffer)
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    response = HttpResponse(buffer.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="{filename}-{stamp}.xlsx"'
    audit.record(AuditLog.Action.EXPORT, object_type=filename, object_label=f"{count} rows")
    return response


class ExcelExportMixin:
    """Add to a ListView; set export_filename and implement export_rows(queryset)."""
    export_filename = "export"
    export_headers: list[str] = []

    def export_rows(self, queryset):  # pragma: no cover - overridden
        raise NotImplementedError

    def get(self, request, *args, **kwargs):
        if request.GET.get("export") == "xlsx":
            queryset = self.get_queryset()
            return xlsx_response(self.export_filename, self.export_headers, self.export_rows(queryset))
        return super().get(request, *args, **kwargs)
