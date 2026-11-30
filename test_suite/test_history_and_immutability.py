"""Tests for django-simple-history audit tracking and approved-report immutability."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse

from apps.accounts.models import Organization, UserProfile
from apps.accounts.roles import assign_user_role, sync_role_groups
from apps.core.models import AccuracyClass, Direction, EvaluationMode, MassUnit, VerdictStatus
from apps.instruments.models import Applicant, Instrument
from apps.reports import models as report_models
from apps.standards.models import ReferenceStandard
from apps.tests.models import WeighingLoadRow, WeighingPerformanceTest

User = get_user_model()


@pytest.fixture
def history_env(db):
    sync_role_groups()
    org = Organization.objects.create(name="Hist Lab", code="HLAB-1", address="Addr", country="India")
    applicant = Applicant.objects.create(name="Scale Maker", address="Addr")
    inst = Instrument.objects.create(
        make="Mettler",
        model_name="IND780",
        serial_no="HIST-001",
        accuracy_class=AccuracyClass.CLASS_III,
        unit=MassUnit.KG,
        max_capacity=Decimal("150"),
        min_capacity=Decimal("1"),
        d=Decimal("0.05"),
        e=Decimal("0.05"),
        n=3000,
    )
    std = ReferenceStandard.objects.create(
        organization=org,
        identifier="STD-H1",
        description="M1 Weights",
        weight_class=ReferenceStandard.WeightClass.M1,
        nominal_range_desc="1-20 kg",
        certificate_no="C-H1",
        calibration_date=date(2026, 1, 1),
        expiry_date=date(2027, 1, 1),
    )
    tester = User.objects.create_user(username="hist_tester", password="pw")
    reviewer = User.objects.create_user(username="hist_reviewer", password="pw")
    superuser = User.objects.create_superuser(username="hist_super", email="s@example.com", password="pw")
    assign_user_role(tester, UserProfile.Role.TESTER, organization=org)
    assign_user_role(reviewer, UserProfile.Role.REVIEWER, organization=org)
    return {
        "org": org,
        "applicant": applicant,
        "inst": inst,
        "std": std,
        "tester": tester,
        "reviewer": reviewer,
        "superuser": superuser,
    }


@pytest.mark.django_db
class TestSimpleHistoryAndImmutability:
    def test_history_tracks_user_and_field_diffs_through_approval(self, client, history_env):
        # Tester creates and edits a report via HTTP
        client.force_login(history_env["tester"])
        create_resp = client.post(
            reverse("reports:create"),
            {
                "report_no": "R76-2026-HIST-1",
                "organization": history_env["org"].pk,
                "applicant": history_env["applicant"].pk,
                "instrument": history_env["inst"].pk,
                "evaluation_mode": EvaluationMode.INITIAL,
                "test_start_date": "2026-11-10",
                "test_location": "Bay 1",
            },
        )
        assert create_resp.status_code == 302
        report = report_models.TestReport.objects.get(report_no="R76-2026-HIST-1")

        client.post(
            reverse("reports:edit", args=[report.pk]),
            {
                "report_no": "R76-2026-HIST-1",
                "organization": history_env["org"].pk,
                "applicant": history_env["applicant"].pk,
                "instrument": history_env["inst"].pk,
                "evaluation_mode": EvaluationMode.INITIAL,
                "test_start_date": "2026-11-10",
                "test_location": "Bay 2",
            },
        )
        report.verdicts.filter(is_applicable=True).update(status=VerdictStatus.PASS)
        client.post(reverse("reports:submit", args=[report.pk]))

        # Reviewer approves
        client.force_login(history_env["reviewer"])
        approve_resp = client.post(reverse("reports:approve", args=[report.pk]))
        assert approve_resp.status_code == 302

        history_qs = report.history.order_by("history_date", "history_id")
        assert history_qs.count() == 5  # Create, Edit location, Overall verdict update, Submit, Approve
        users = [h.history_user for h in history_qs]
        assert users == [
            history_env["tester"],
            history_env["tester"],
            history_env["tester"],
            history_env["tester"],
            history_env["reviewer"],
        ]

        # History view renders field changes cleanly
        hist_resp = client.get(reverse("reports:history", args=[report.pk]))
        assert hist_resp.status_code == 200
        html = hist_resp.content.decode()
        assert "Bay 1" in html and "Bay 2" in html
        assert "APPROVED" in html

    def test_approved_report_and_children_are_immutable_in_orm_views_and_admin(self, client, rf, history_env):
        report = report_models.TestReport.objects.create(
            report_no="R76-2026-LOCK-1",
            organization=history_env["org"],
            applicant=history_env["applicant"],
            instrument=history_env["inst"],
            test_start_date=date(2026, 11, 10),
            test_location="Bay 1",
            tester=history_env["tester"],
            status=report_models.TestReport.WorkflowStatus.SUBMITTED,
        )
        std_link = report_models.ReportReferenceStandard.objects.create(
            report=report,
            reference_standard=history_env["std"],
            certificate_no_snapshot="C-H1",
            expiry_date_snapshot=date(2027, 1, 1),
        )
        verdict, _ = report_models.TestVerdict.objects.update_or_create(
            report=report,
            test_code=report_models.TestVerdict.TestCode.WEIGHING,
            defaults={"status": VerdictStatus.PASS},
        )
        w_test = WeighingPerformanceTest.objects.create(report=report, verdict=VerdictStatus.PASS)
        w_row = WeighingLoadRow.objects.create(
            test=w_test,
            step_order=1,
            direction=Direction.ASC,
            load_L=Decimal("10"),
            indication_I=Decimal("10"),
        )

        # Draft/Submitted child rows have history
        assert w_row.history.count() == 1
        assert history_env["inst"].history.count() == 1

        # Transition SUBMITTED -> APPROVED succeeds
        report.status = report_models.TestReport.WorkflowStatus.APPROVED
        report.reviewer = history_env["reviewer"]
        report.save()
        assert report.is_locked is True

        # ORM edits & deletes on approved report and its children must fail
        report.test_location = "Tampered"
        with pytest.raises(ValidationError, match="Approved or archived reports cannot be edited"):
            report.full_clean()
        with pytest.raises(report_models.ApprovedReportImmutableError):
            report.save()
        with pytest.raises(report_models.ApprovedReportImmutableError):
            report.delete()

        w_row.indication_I = Decimal("99")
        with pytest.raises(report_models.ApprovedReportImmutableError):
            w_row.save()
        with pytest.raises(report_models.ApprovedReportImmutableError), transaction.atomic():
            w_row.delete()

        with pytest.raises(report_models.ApprovedReportImmutableError):
            WeighingLoadRow.objects.create(
                test=w_test,
                step_order=2,
                direction=Direction.ASC,
                load_L=Decimal("20"),
                indication_I=Decimal("20"),
            )

        verdict.status = VerdictStatus.FAIL
        with pytest.raises(report_models.ApprovedReportImmutableError):
            verdict.save()
        with pytest.raises(report_models.ApprovedReportImmutableError), transaction.atomic():
            std_link.delete()

        # Views block editing/submitting/approving/wizard on approved report
        client.force_login(history_env["tester"])
        assert client.get(reverse("reports:edit", args=[report.pk])).status_code == 403
        assert client.get(reverse("tests:wizard_step3", args=[report.pk])).status_code == 403
        assert client.post(reverse("reports:submit", args=[report.pk])).status_code == 403

        client.force_login(history_env["reviewer"])
        assert client.post(reverse("reports:reject", args=[report.pk])).status_code == 403

        # Django Admin denies change & delete on locked report and children
        req = rf.get("/admin/")
        req.user = history_env["superuser"]
        assert admin.site._registry[report_models.TestReport].has_change_permission(req, report) is False
        assert admin.site._registry[report_models.TestReport].has_delete_permission(req, report) is False
        assert admin.site._registry[WeighingPerformanceTest].has_change_permission(req, w_test) is False
        assert admin.site._registry[WeighingLoadRow].has_change_permission(req, w_row) is False
        assert admin.site._registry[WeighingLoadRow].has_delete_permission(req, w_row) is False
        assert admin.site._registry[report_models.TestVerdict].has_change_permission(req, verdict) is False
