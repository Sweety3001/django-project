"""Django admin configuration for all OIML R 76-2 test sheets and measurement rows."""

from __future__ import annotations

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from apps.tests.models import (
    CreepObservationRow,
    CreepTest,
    DiscriminationRow,
    DiscriminationTest,
    EccentricityRow,
    EccentricityTest,
    RepeatabilityRow,
    RepeatabilityTest,
    SensitivityRow,
    SensitivityTest,
    SpanStabilityRunRow,
    SpanStabilityTest,
    TareLoadRow,
    TareTest,
    TemperatureLoadRow,
    TemperatureTest,
    VoltageLoadRow,
    VoltageVariationTest,
    WeighingLoadRow,
    WeighingPerformanceTest,
    ZeroSettingRow,
    ZeroSettingTest,
)

_MEASUREMENT_READONLY = ("pre_rounding_P", "error_E", "corrected_error_Ec", "mpe_limit", "is_pass")


class _LockedReportChildAdmin(SimpleHistoryAdmin):
    """Prevents editing or deleting test sheets and rows once the parent report is approved."""

    @staticmethod
    def _parent_report(obj):
        if obj is None:
            return None
        if hasattr(obj, "report"):
            return obj.report
        if hasattr(obj, "test"):
            return obj.test.report
        return None

    def has_change_permission(self, request, obj=None):
        report = self._parent_report(obj)
        if report is not None and report.is_locked:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        report = self._parent_report(obj)
        if report is not None and report.is_locked:
            return False
        return super().has_delete_permission(request, obj)


# ---------------------------------------------------------------------------
# Inlines attached to TestReportAdmin (via apps.reports.admin)
# ---------------------------------------------------------------------------


class _TestHeaderInlineBase(admin.StackedInline):
    extra = 0
    show_change_link = True


class ZeroSettingTestInline(_TestHeaderInlineBase):
    model = ZeroSettingTest


class WeighingPerformanceTestInline(_TestHeaderInlineBase):
    model = WeighingPerformanceTest


class EccentricityTestInline(_TestHeaderInlineBase):
    model = EccentricityTest


class DiscriminationTestInline(_TestHeaderInlineBase):
    model = DiscriminationTest


class RepeatabilityTestInline(_TestHeaderInlineBase):
    model = RepeatabilityTest


class TareTestInline(_TestHeaderInlineBase):
    model = TareTest
    readonly_fields = ("tare_setting_error_ET", "tare_setting_limit", "tare_setting_pass")


class SensitivityTestInline(_TestHeaderInlineBase):
    model = SensitivityTest


class TemperatureTestInline(_TestHeaderInlineBase):
    model = TemperatureTest
    readonly_fields = ("max_zero_drift_rate",)


class VoltageVariationTestInline(_TestHeaderInlineBase):
    model = VoltageVariationTest


class CreepTestInline(_TestHeaderInlineBase):
    model = CreepTest
    readonly_fields = ("zero_return_diff", "zero_return_pass")


class SpanStabilityTestInline(_TestHeaderInlineBase):
    model = SpanStabilityTest
    readonly_fields = ("max_inter_run_diff", "allowed_inter_run_diff")


# ---------------------------------------------------------------------------
# Row Inlines attached to each Test Header Admin
# ---------------------------------------------------------------------------


class ZeroSettingRowInline(admin.TabularInline):
    model = ZeroSettingRow
    extra = 0
    readonly_fields = ("zero_error_E0", "max_allowed_error", "is_pass")


class WeighingLoadRowInline(admin.TabularInline):
    model = WeighingLoadRow
    extra = 0
    readonly_fields = _MEASUREMENT_READONLY


class EccentricityRowInline(admin.TabularInline):
    model = EccentricityRow
    extra = 0
    readonly_fields = _MEASUREMENT_READONLY


class DiscriminationRowInline(admin.TabularInline):
    model = DiscriminationRow
    extra = 0
    readonly_fields = ("is_pass",)


class RepeatabilityRowInline(admin.TabularInline):
    model = RepeatabilityRow
    extra = 0
    readonly_fields = _MEASUREMENT_READONLY


class TareLoadRowInline(admin.TabularInline):
    model = TareLoadRow
    extra = 0
    readonly_fields = _MEASUREMENT_READONLY


class SensitivityRowInline(admin.TabularInline):
    model = SensitivityRow
    extra = 0
    readonly_fields = ("displacement_mm", "is_pass")


class TemperatureLoadRowInline(admin.TabularInline):
    model = TemperatureLoadRow
    extra = 0
    readonly_fields = _MEASUREMENT_READONLY


class VoltageLoadRowInline(admin.TabularInline):
    model = VoltageLoadRow
    extra = 0
    readonly_fields = _MEASUREMENT_READONLY


class CreepObservationRowInline(admin.TabularInline):
    model = CreepObservationRow
    extra = 0
    readonly_fields = ("pre_rounding_P", "creep_delta_P", "is_pass")


class SpanStabilityRunRowInline(admin.TabularInline):
    model = SpanStabilityRunRow
    extra = 0
    readonly_fields = _MEASUREMENT_READONLY


# ---------------------------------------------------------------------------
# Test Header ModelAdmins (with inline row editing)
# ---------------------------------------------------------------------------


@admin.register(ZeroSettingTest)
class ZeroSettingTestAdmin(_LockedReportChildAdmin):
    list_display = ("report", "zero_device_type", "pos_zero_range_pct", "neg_zero_range_pct", "verdict")
    list_filter = ("verdict", "zero_device_type")
    search_fields = ("report__report_no", "notes")
    autocomplete_fields = ("report",)
    inlines = (ZeroSettingRowInline,)


@admin.register(WeighingPerformanceTest)
class WeighingPerformanceTestAdmin(_LockedReportChildAdmin):
    list_display = ("report", "ambient_temp_c", "initial_zero_E0", "verdict")
    list_filter = ("verdict",)
    search_fields = ("report__report_no", "notes")
    autocomplete_fields = ("report",)
    inlines = (WeighingLoadRowInline,)


@admin.register(EccentricityTest)
class EccentricityTestAdmin(_LockedReportChildAdmin):
    list_display = ("report", "test_load_L", "initial_zero_E0", "receptor_geometry", "verdict")
    list_filter = ("verdict",)
    search_fields = ("report__report_no", "receptor_geometry")
    autocomplete_fields = ("report",)
    inlines = (EccentricityRowInline,)


@admin.register(DiscriminationTest)
class DiscriminationTestAdmin(_LockedReportChildAdmin):
    list_display = ("report", "verdict")
    list_filter = ("verdict",)
    search_fields = ("report__report_no",)
    autocomplete_fields = ("report",)
    inlines = (DiscriminationRowInline,)


@admin.register(RepeatabilityTest)
class RepeatabilityTestAdmin(_LockedReportChildAdmin):
    list_display = ("report", "verdict")
    list_filter = ("verdict",)
    search_fields = ("report__report_no",)
    autocomplete_fields = ("report",)
    inlines = (RepeatabilityRowInline,)


@admin.register(TareTest)
class TareTestAdmin(_LockedReportChildAdmin):
    list_display = ("report", "tare_device_type", "tare_setting_error_ET", "tare_setting_pass", "verdict")
    list_filter = ("verdict", "tare_device_type", "tare_setting_pass")
    search_fields = ("report__report_no",)
    autocomplete_fields = ("report",)
    readonly_fields = ("tare_setting_error_ET", "tare_setting_limit", "tare_setting_pass")
    inlines = (TareLoadRowInline,)


@admin.register(SensitivityTest)
class SensitivityTestAdmin(_LockedReportChildAdmin):
    list_display = ("report", "verdict")
    list_filter = ("verdict",)
    search_fields = ("report__report_no",)
    autocomplete_fields = ("report",)
    inlines = (SensitivityRowInline,)


@admin.register(TemperatureTest)
class TemperatureTestAdmin(_LockedReportChildAdmin):
    list_display = ("report", "chamber_id", "max_zero_drift_rate", "verdict")
    list_filter = ("verdict",)
    search_fields = ("report__report_no", "chamber_id")
    autocomplete_fields = ("report",)
    readonly_fields = ("max_zero_drift_rate",)
    inlines = (TemperatureLoadRowInline,)


@admin.register(VoltageVariationTest)
class VoltageVariationTestAdmin(_LockedReportChildAdmin):
    list_display = ("report", "supply_mode", "nominal_voltage_v", "verdict")
    list_filter = ("verdict", "supply_mode")
    search_fields = ("report__report_no",)
    autocomplete_fields = ("report",)
    inlines = (VoltageLoadRowInline,)


@admin.register(CreepTest)
class CreepTestAdmin(_LockedReportChildAdmin):
    list_display = ("report", "test_load_L", "terminated_at_30min", "zero_return_diff", "zero_return_pass", "verdict")
    list_filter = ("verdict", "terminated_at_30min", "zero_return_pass")
    search_fields = ("report__report_no",)
    autocomplete_fields = ("report",)
    readonly_fields = ("zero_return_diff", "zero_return_pass")
    inlines = (CreepObservationRowInline,)


@admin.register(SpanStabilityTest)
class SpanStabilityTestAdmin(_LockedReportChildAdmin):
    list_display = ("report", "test_load_L", "max_inter_run_diff", "allowed_inter_run_diff", "verdict")
    list_filter = ("verdict",)
    search_fields = ("report__report_no",)
    autocomplete_fields = ("report",)
    readonly_fields = ("max_inter_run_diff", "allowed_inter_run_diff")
    inlines = (SpanStabilityRunRowInline,)


# ---------------------------------------------------------------------------
# Individual Row ModelAdmins (searchable & filterable across sessions)
# ---------------------------------------------------------------------------


@admin.register(ZeroSettingRow)
class ZeroSettingRowAdmin(_LockedReportChildAdmin):
    list_display = ("test", "check_type", "preload_L", "indication_I", "delta_L", "zero_error_E0", "is_pass")
    list_filter = ("check_type", "is_pass")
    search_fields = ("test__report__report_no",)
    autocomplete_fields = ("test",)
    readonly_fields = ("zero_error_E0", "max_allowed_error", "is_pass")


@admin.register(WeighingLoadRow)
class WeighingLoadRowAdmin(_LockedReportChildAdmin):
    list_display = ("test", "direction", "step_order", "load_L", "indication_I", "corrected_error_Ec", "mpe_limit", "is_pass")
    list_filter = ("direction", "is_pass")
    search_fields = ("test__report__report_no",)
    autocomplete_fields = ("test", "instrument_range")
    readonly_fields = _MEASUREMENT_READONLY


@admin.register(EccentricityRow)
class EccentricityRowAdmin(_LockedReportChildAdmin):
    list_display = ("test", "position_code", "position_label", "load_L", "indication_I", "corrected_error_Ec", "is_pass")
    list_filter = ("position_code", "is_pass")
    search_fields = ("test__report__report_no", "position_code", "position_label")
    autocomplete_fields = ("test",)
    readonly_fields = _MEASUREMENT_READONLY


@admin.register(DiscriminationRow)
class DiscriminationRowAdmin(_LockedReportChildAdmin):
    list_display = ("test", "base_load_L", "extra_load_added", "indication_before_I", "indication_after_I", "is_pass")
    list_filter = ("is_pass",)
    search_fields = ("test__report__report_no",)
    autocomplete_fields = ("test",)
    readonly_fields = ("is_pass",)


@admin.register(RepeatabilityRow)
class RepeatabilityRowAdmin(_LockedReportChildAdmin):
    list_display = ("test", "series_label", "run_number", "load_L", "indication_I", "corrected_error_Ec", "is_pass")
    list_filter = ("series_label", "is_pass")
    search_fields = ("test__report__report_no", "series_label")
    autocomplete_fields = ("test",)
    readonly_fields = _MEASUREMENT_READONLY


@admin.register(TareLoadRow)
class TareLoadRowAdmin(_LockedReportChildAdmin):
    list_display = ("test", "tare_value_T", "direction", "step_order", "load_L", "corrected_error_Ec", "is_pass")
    list_filter = ("direction", "is_pass")
    search_fields = ("test__report__report_no",)
    autocomplete_fields = ("test",)
    readonly_fields = _MEASUREMENT_READONLY


@admin.register(SensitivityRow)
class SensitivityRowAdmin(_LockedReportChildAdmin):
    list_display = ("test", "base_load_L", "extra_load_mpe", "displacement_mm", "min_required_mm", "is_pass")
    list_filter = ("is_pass",)
    search_fields = ("test__report__report_no",)
    autocomplete_fields = ("test",)
    readonly_fields = ("displacement_mm", "is_pass")


@admin.register(TemperatureLoadRow)
class TemperatureLoadRowAdmin(_LockedReportChildAdmin):
    list_display = ("test", "step_index", "chamber_temp_c", "direction", "load_L", "corrected_error_Ec", "is_pass")
    list_filter = ("chamber_temp_c", "direction", "is_pass")
    search_fields = ("test__report__report_no",)
    autocomplete_fields = ("test",)
    readonly_fields = _MEASUREMENT_READONLY


@admin.register(VoltageLoadRow)
class VoltageLoadRowAdmin(_LockedReportChildAdmin):
    list_display = ("test", "test_voltage_v", "direction", "load_L", "corrected_error_Ec", "is_pass")
    list_filter = ("test_voltage_v", "direction", "is_pass")
    search_fields = ("test__report__report_no",)
    autocomplete_fields = ("test",)
    readonly_fields = _MEASUREMENT_READONLY


@admin.register(CreepObservationRow)
class CreepObservationRowAdmin(_LockedReportChildAdmin):
    list_display = ("test", "elapsed_minutes", "indication_I", "pre_rounding_P", "creep_delta_P", "is_pass")
    list_filter = ("elapsed_minutes", "is_pass")
    search_fields = ("test__report__report_no",)
    autocomplete_fields = ("test",)
    readonly_fields = ("pre_rounding_P", "creep_delta_P", "is_pass")


@admin.register(SpanStabilityRunRow)
class SpanStabilityRunRowAdmin(_LockedReportChildAdmin):
    list_display = ("test", "run_index", "measured_at", "ambient_temp_c", "load_L", "corrected_error_Ec", "is_pass")
    list_filter = ("is_pass", "measured_at")
    search_fields = ("test__report__report_no",)
    autocomplete_fields = ("test",)
    readonly_fields = _MEASUREMENT_READONLY
