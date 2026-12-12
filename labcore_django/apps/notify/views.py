from django.contrib.auth.mixins import PermissionRequiredMixin
from django.views.generic import ListView

from apps.core.exports import ExcelExportMixin

from .models import MessageLog


class MessageLogListView(PermissionRequiredMixin, ExcelExportMixin, ListView):
    permission_required = "notify.view_messagelog"
    template_name = "notify/message_list.html"
    context_object_name = "logs"
    paginate_by = 50
    export_filename = "messages"
    export_headers = ["Queued", "Channel", "Template", "To", "Customer", "Status", "Provider", "Attempts", "Error"]

    def get_queryset(self):
        qs = MessageLog.objects.select_related("customer")
        for key in ("channel", "status", "template_key"):
            if self.request.GET.get(key):
                qs = qs.filter(**{key: self.request.GET[key]})
        return qs

    def export_rows(self, queryset):
        for log in queryset:
            yield [log.queued_at, log.get_channel_display(), log.template_key, log.masked_to,
                   log.customer.party_name if log.customer else "", log.get_status_display(), log.provider, log.attempts, log.error]

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "page_title": "Message log", "active_module": "messages",
                "channels": MessageLog.Channel.choices, "statuses": MessageLog.Status.choices}
