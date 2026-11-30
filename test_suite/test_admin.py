"""Tests for Django Admin registration, filters, search, and TestSession inlines."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django.apps import apps
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.accounts.models import Organization
from apps.core.models import AccuracyClass, AuditLog, MassUnit
from apps.instruments.models import Applicant, Instrument
from apps.reports import models as report_models
from apps.tests.models import WeighingLoadRow, WeighingPerformanceTest

User = get_user_model()

LOCAL_APP_LABELS = {"core", "accounts", "instruments", "standards", "reports", "r76_tests"}


def test_all_local_models_are_registered_with_display_filter_and_search():
    registered = admin.site._registry
    local_models = [
        model
        for app_label in LOCAL_APP_LABELS
        for model in apps.get_app_config(app_label).get_models()
        if not model._meta.model_name.startswith("historical")
    ]
    assert len(local_models) == 33

    for model in local_models:
        assert model in registered, f"{model.__name__} is not registered in Django admin"
        model_admin = registered[model]
        assert len(model_admin.list_display) >= 1, f"{model.__name__} missing list_display"
        assert len(model_admin.list_filter) >= 1, f"{model.__name__} missing list_filter"
        assert len(model_admin.search_fields) >= 1, f"{model.__name__} missing search_fields"


def test_test_report_admin_and_test_sheet_inlines():
    report_admin = admin.site._registry[report_models.TestReport]
    inline_models = {inline.model for inline in report_admin.inlines}
    assert report_models.ReportReferenceStandard in inline_models
    assert report_models.TestVerdict in inline_models
    assert WeighingPerformanceTest in inline_models

    weighing_admin = admin.site._registry[WeighingPerformanceTest]
    weighing_inline_models = {inline.model for inline in weighing_admin.inlines}
    assert WeighingLoadRow in weighing_inline_models


def test_audit_log_admin_is_read_only(rf):
    request = rf.get("/admin/")
    audit_admin = admin.site._registry[AuditLog]
    assert audit_admin.has_add_permission(request) is False
    assert audit_admin.has_change_permission(request) is False
    assert audit_admin.has_delete_permission(request) is False


@pytest.mark.django_db
def test_admin_pages_render_with_inlines(client):
    superuser = User.objects.create_superuser(username="admin1", email="a@example.com", password="pw")
    tester = User.objects.create_user(username="tester1", password="pw")
    org = Organization.objects.create(name="Lab", code="LAB-1", address="Addr", country="IN")
    applicant = Applicant.objects.create(name="Maker", address="Addr")
    inst = Instrument.objects.create(
        make="Mettler",
        model_name="ICS",
        serial_no="S1",
        accuracy_class=AccuracyClass.CLASS_III,
        unit=MassUnit.KG,
        max_capacity=Decimal("150"),
        min_capacity=Decimal("1"),
        d=Decimal("0.05"),
        e=Decimal("0.05"),
        n=3000,
    )
    report = report_models.TestReport.objects.create(
        report_no="R76-2026-100",
        organization=org,
        applicant=applicant,
        instrument=inst,
        test_start_date=date(2026, 11, 1),
        test_location="Lab",
        tester=tester,
    )
    w_test = WeighingPerformanceTest.objects.create(report=report)

    client.force_login(superuser)

    assert client.get(reverse("admin:reports_testreport_changelist")).status_code == 200
    assert client.get(reverse("admin:reports_testreport_change", args=[report.pk])).status_code == 200
    assert client.get(reverse("admin:r76_tests_weighingperformancetest_change", args=[w_test.pk])).status_code == 200
