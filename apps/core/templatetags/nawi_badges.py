from django import template
from django.utils.html import format_html

register = template.Library()

_STATUS_MAP = {
    "DRAFT": ("nawi-badge-muted", "Draft"),
    "CHANGES_REQUESTED": ("nawi-badge-warn", "Changes requested"),
    "SUBMITTED": ("nawi-badge-info", "Submitted"),
    "APPROVED": ("nawi-badge-pass", "Approved"),
    "REJECTED": ("nawi-badge-fail", "Rejected"),
    "ARCHIVED": ("nawi-badge-muted", "Archived"),
}

_VERDICT_MAP = {
    "PASS": ("nawi-badge-pass", "Pass"),
    "FAIL": ("nawi-badge-fail", "Fail"),
    "INCOMPLETE": ("nawi-badge-warn", "Incomplete"),
    "NA": ("nawi-badge-muted", "N/A"),
    "N/A": ("nawi-badge-muted", "N/A"),
}


@register.simple_tag
def status_badge(status, label=None):
    key = (status or "").upper()
    css_class, default_text = _STATUS_MAP.get(key, ("nawi-badge-muted", status or "Unknown"))
    text = label or default_text
    return format_html('<span class="nawi-badge {}">{}</span>', css_class, text)


@register.simple_tag
def verdict_badge(status, label=None):
    key = (status or "").upper()
    css_class, default_text = _VERDICT_MAP.get(key, ("nawi-badge-warn", status or "Incomplete"))
    text = label or default_text
    return format_html('<span class="nawi-badge {}">{}</span>', css_class, text)
