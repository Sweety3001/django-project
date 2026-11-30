"""Django admin configuration for applicants, NAWI instruments, and ranges."""

from __future__ import annotations

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from apps.instruments.models import Applicant, Instrument, InstrumentRange


class InstrumentRangeInline(admin.TabularInline):
    model = InstrumentRange
    extra = 0


@admin.register(Applicant)
class ApplicantAdmin(SimpleHistoryAdmin):
    list_display = ("name", "role", "contact_person", "email", "phone", "created_at")
    list_filter = ("role",)
    search_fields = ("name", "contact_person", "email", "address")
    readonly_fields = ("created_at",)


@admin.register(Instrument)
class InstrumentAdmin(SimpleHistoryAdmin):
    list_display = (
        "make",
        "model_name",
        "serial_no",
        "accuracy_class",
        "max_capacity",
        "min_capacity",
        "e",
        "d",
        "n",
        "unit",
        "range_mode",
    )
    list_filter = (
        "accuracy_class",
        "indication_type",
        "range_mode",
        "unit",
        "has_auxiliary_device",
        "is_mechanical_digital",
        "power_type",
    )
    search_fields = ("make", "model_name", "serial_no", "type_approval_no")
    readonly_fields = ("created_at",)
    inlines = (InstrumentRangeInline,)


@admin.register(InstrumentRange)
class InstrumentRangeAdmin(SimpleHistoryAdmin):
    list_display = ("instrument", "range_index", "min_capacity", "max_capacity", "e", "d", "n", "unit")
    list_filter = ("unit", "instrument__accuracy_class")
    search_fields = ("instrument__make", "instrument__model_name", "instrument__serial_no")
    autocomplete_fields = ("instrument",)
