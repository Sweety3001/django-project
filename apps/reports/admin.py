"""Django admin configuration for TestReport (TestSession), standards links, and verdicts."""

from __future__ import annotations

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from apps.reports.models import ReportNumberSequence, ReportReferenceStandard, TestReport, TestVerdict
from apps.tests.admin import (
    CreepTestInline,
    DiscriminationTestInline,
    EccentricityTestInline,
    RepeatabilityTestInline,
    SensitivityTestInline,
    SpanStabilityTestInline,
    TareTestInline,
    TemperatureTestInline,
    VoltageVariationTestInline,
    WeighingPerformanceTestInline,
    ZeroSettingTestInline,
)


class ReportReferenceStandardInline(admin.TabularInline):
    model = ReportReferenceStandard
    extra = 0
    autocomplete_fields = ("reference_standard",)


class TestVerdictInline(admin.TabularInline):
    model = TestVerdict
    extra = 0
    readonly_fields = ("evaluated_at",)


@admin.register(TestReport)
class TestReportAdmin(SimpleHistoryAdmin):
    list_display = (
        "report_no",
        "revision",
        "instrument",
        "applicant",
        "evaluation_mode",
        "status",
        "overall_verdict",
        "test_start_date",
        "tester",
        "reviewer",
    )
    list_filter = (
        "status",
        "overall_verdict",
        "evaluation_mode",
        "organization",
        "instrument__accuracy_class",
        "test_start_date",
    )
    search_fields = (
        "report_no",
        "instrument__make",
        "instrument__model_name",
        "instrument__serial_no",
        "applicant__name",
        "test_location",
        "tester__username",
        "reviewer__username",
    )
    autocomplete_fields = ("organization", "applicant", "manufacturer", "instrument", "tester", "reviewer", "supersedes")
    readonly_fields = ("approved_snapshot", "sha256_digest", "created_at", "updated_at")
    date_hierarchy = "test_start_date"
    inlines = (
        ReportReferenceStandardInline,
        TestVerdictInline,
        ZeroSettingTestInline,
        WeighingPerformanceTestInline,
        EccentricityTestInline,
        DiscriminationTestInline,
        RepeatabilityTestInline,
        TareTestInline,
        SensitivityTestInline,
        TemperatureTestInline,
        VoltageVariationTestInline,
        CreepTestInline,
        SpanStabilityTestInline,
    )

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.is_locked:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.is_locked:
            return False
        return super().has_delete_permission(request, obj)


@admin.register(ReportReferenceStandard)
class ReportReferenceStandardAdmin(SimpleHistoryAdmin):
    list_display = ("report", "reference_standard", "certificate_no_snapshot", "expiry_date_snapshot")
    list_filter = ("expiry_date_snapshot", "reference_standard__weight_class")
    search_fields = ("report__report_no", "reference_standard__identifier", "certificate_no_snapshot")
    autocomplete_fields = ("report", "reference_standard")

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.report.is_locked:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.report.is_locked:
            return False
        return super().has_delete_permission(request, obj)


@admin.register(TestVerdict)
class TestVerdictAdmin(SimpleHistoryAdmin):
    list_display = (
        "report",
        "test_code",
        "is_applicable",
        "status",
        "max_observed_error",
        "applicable_mpe",
        "evaluated_at",
    )
    list_filter = ("test_code", "status", "is_applicable")
    search_fields = ("report__report_no", "remarks")
    autocomplete_fields = ("report",)
    readonly_fields = ("evaluated_at",)

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.report.is_locked:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.report.is_locked:
            return False
        return super().has_delete_permission(request, obj)


@admin.register(ReportNumberSequence)
class ReportNumberSequenceAdmin(admin.ModelAdmin):
    list_display = ("year", "last_number")
    list_filter = ("year",)
    search_fields = ("year",)
