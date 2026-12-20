"""Small UI helpers, available in every template (registered as a builtin in settings).

{% icon "invoice" %} draws one icon from static/img/icons.svg. Icons are decorative (aria-hidden):
the text next to them carries the meaning.
"""
from django import template
from django.templatetags.static import static
from django.utils.html import format_html

register = template.Library()


@register.simple_tag
def icon(name, extra_class=""):
    return format_html('<svg class="icon {}" aria-hidden="true" focusable="false"><use href="{}#{}"></use></svg>',
                       extra_class, static("img/icons.svg"), name)


NAV_SECTIONS = {
    "lab": {"inward", "my_work", "inward_register", "form_links", "requests", "lab_panel", "board", "test_types"},
    "business": {"parties", "items"},
    "money": {"billing", "receipts", "purchases", "expenses", "stock", "cash_bank", "reports"},
    "admin": {"users", "roles", "integrations", "tools", "settings", "company", "messages", "audit"},
}


@register.filter
def nav_section(active_module):
    """Which sidebar section holds the open page, so that section starts unfolded."""
    for section, modules in NAV_SECTIONS.items():
        if active_module in modules:
            return section
    return ""
