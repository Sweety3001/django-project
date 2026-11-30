"""Django admin configuration for calibrated reference standard weight sets."""

from __future__ import annotations

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from apps.standards.models import ReferenceStandard


@admin.register(ReferenceStandard)
class ReferenceStandardAdmin(SimpleHistoryAdmin):
    list_display = (
        "identifier",
        "weight_class",
        "nominal_range_desc",
        "certificate_no",
        "calibration_date",
        "expiry_date",
        "organization",
        "is_active",
    )
    list_filter = ("weight_class", "is_active", "organization", "expiry_date")
    search_fields = ("identifier", "description", "certificate_no", "calibrated_by", "organization__name")
    autocomplete_fields = ("organization",)
    date_hierarchy = "expiry_date"
