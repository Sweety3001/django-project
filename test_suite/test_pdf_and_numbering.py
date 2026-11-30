"""Tests for approval snapshot, SHA-256 sealing, A4 PDF generation, download permissions, and auto-numbering."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.urls import reverse

from apps.accounts.models import Organization, UserProfile
from apps.accounts.roles import assign_user_role, sync_role_groups
from apps.core.models import AccuracyClass, Direction, EvaluationMode, MassUnit, VerdictStatus
from apps.instruments.models import Applicant, Instrument
from apps.reports import models as report_models
from apps.reports.pdf import compute_snapshot_sha256
from apps.standards.models import ReferenceStandard
from apps.tests.models import (
    EccentricityRow,
    EccentricityTest,
    RepeatabilityRow,
    RepeatabilityTest,
    TareLoadRow,
    TareTest,
    WeighingLoadRow,
    WeighingPerformanceTest,
    ZeroSettingRow,
    ZeroSettingTest,
)
from apps.tests.services import (
    evaluate_and_save_eccentricity,
    evaluate_and_save_repeatability,
    evaluate_and_save_weighing,
    evaluate_and_save_zero_and_tare,
)

User = get_user_model()


@pytest.fixture
def pdf_env(db):
    sync_role_groups()
    org = Organization.objects.create(
        name="National Metrology Lab",
        code="NML-01",
        address="10 Calibration Rd",
        country="India",
        accreditation_no="ISO-17025-999",
    )
    applicant = Applicant.objects.create(name="Precision Balances Ltd", address="Plot 42")
    inst = Instrument.objects.create(
        make="Mettler",
        model_name="ICS689",
        serial_no="PDF-SN-001",
        accuracy_class=AccuracyClass.CLASS_III,
        indication_type=Instrument.IndicationType.DIGITAL,
        unit=MassUnit.KG,
        max_capacity=Decimal("150"),
        min_capacity=Decimal("1"),
        d=Decimal("0.05"),
        e=Decimal("0.05"),
        n=3000,
    )
    std = ReferenceStandard.objects.create(
        organization=org,
        identifier="STD-PDF-1",
        description="M1 Cast Iron Weights",
        weight_class=ReferenceStandard.WeightClass.M1,
        nominal_range_desc="1 kg - 50 kg",
        certificate_no="CERT-PDF-2026",
        calibration_date=date(2026, 1, 10),
        expiry_date=date(2027, 1, 10),
        calibrated_by="NPL",
    )
    tester = User.objects.create_user(username="pdf_tester", first_name="Asha", last_name="Tester", password="pw")
    reviewer = User.objects.create_user(username="pdf_reviewer", first_name="Ravi", last_name="Reviewer", password="pw")
    admin_user = User.objects.create_user(username="pdf_admin", password="pw")
    viewer_less = User.objects.create_user(username="no_perm_user", password="pw")
    assign_user_role(tester, UserProfile.Role.TESTER, organization=org)
    assign_user_role(reviewer, UserProfile.Role.REVIEWER, organization=org)
    assign_user_role(admin_user, UserProfile.Role.ADMIN, organization=org)
    return {
        "org": org,
        "applicant": applicant,
        "inst": inst,
        "std": std,
        "tester": tester,
        "reviewer": reviewer,
        "admin_user": admin_user,
        "viewer_less": viewer_less,
    }


def _populate_complete_initial_tests(report: report_models.TestReport, std: ReferenceStandard) -> None:
    report_models.ReportReferenceStandard.objects.create(
        report=report,
        reference_standard=std,
        certificate_no_snapshot=std.certificate_no,
        expiry_date_snapshot=std.expiry_date,
    )
    zt = ZeroSettingTest.objects.create(report=report)
    ZeroSettingRow.objects.create(test=zt, preload_L=Decimal("0"), indication_I=Decimal("0"), delta_L=Decimal("0.025"))
    tt = TareTest.objects.create(report=report)
    for step, lv in enumerate((1, 20, 50, 80, 100), start=1):
        TareLoadRow.objects.create(
            test=tt, tare_value_T=Decimal("20"), direction="ASC", step_order=step, load_L=Decimal(lv), indication_I=Decimal(lv)
        )
    evaluate_and_save_zero_and_tare(report, zt, tt, {"tare_load_T": Decimal("20"), "indication_I": Decimal("0"), "delta_L": Decimal("0.025")})

    wt = WeighingPerformanceTest.objects.create(report=report, initial_zero_E0=Decimal("0"))
    for step, lv in enumerate((1, 25, 50, 100, 150), start=1):
        WeighingLoadRow.objects.create(test=wt, step_order=step, direction=Direction.ASC, load_L=Decimal(lv), indication_I=Decimal(lv))
    for step, lv in enumerate((150, 100, 50, 25, 1), start=1):
        WeighingLoadRow.objects.create(test=wt, step_order=step, direction=Direction.DESC, load_L=Decimal(lv), indication_I=Decimal(lv))
    evaluate_and_save_weighing(report, wt)

    et = EccentricityTest.objects.create(report=report, test_load_L=Decimal("50"))
    for code, lbl in (("CENTER", "Center"), ("POS_1", "P1"), ("POS_2", "P2"), ("POS_3", "P3"), ("POS_4", "P4")):
        EccentricityRow.objects.create(test=et, position_code=code, position_label=lbl, load_L=Decimal("50"), indication_I=Decimal("50"))
    evaluate_and_save_eccentricity(report, et)

    rt = RepeatabilityTest.objects.create(report=report)
    for run in (1, 2, 3):
        RepeatabilityRow.objects.create(test=rt, series_label="50%", run_number=run, load_L=Decimal("75"), indication_I=Decimal("75"))
    evaluate_and_save_repeatability(report, rt)


@pytest.mark.django_db
class TestApprovalSnapshotDigestAndPdf:
    def test_approval_generates_snapshot_matching_sha256_valid_pdf_and_locks_report(self, client, pdf_env):
        report = report_models.TestReport.objects.create(
            organization=pdf_env["org"],
            applicant=pdf_env["applicant"],
            instrument=pdf_env["inst"],
            evaluation_mode=EvaluationMode.INITIAL,
            test_start_date=date(2026, 11, 25),
            test_location="Main Bay",
            tester=pdf_env["tester"],
        )
        _populate_complete_initial_tests(report, pdf_env["std"])
        assert report.overall_verdict == VerdictStatus.PASS

        client.force_login(pdf_env["tester"])
        assert client.post(reverse("reports:submit", args=[report.pk])).status_code == 302
        # Unapproved report has no PDF yet (404)
        assert client.get(reverse("reports:download_pdf", args=[report.pk])).status_code == 404

        client.force_login(pdf_env["reviewer"])
        app_resp = client.post(reverse("reports:approve", args=[report.pk]))
        assert app_resp.status_code == 302

        report.refresh_from_db()
        assert report.status == report_models.TestReport.WorkflowStatus.APPROVED
        assert report.is_locked is True
        assert report.approved_snapshot is not None
        assert len(report.sha256_digest) == 64

        # Canonical JSON SHA-256 matches stored digest
        assert compute_snapshot_sha256(report.approved_snapshot) == report.sha256_digest

        snap = report.approved_snapshot
        assert snap["header"]["report_no"] == report.report_no
        assert snap["instrument"]["serial_no"] == "PDF-SN-001"
        assert snap["reference_standards"][0]["certificate_no_snapshot"] == "CERT-PDF-2026"
        assert snap["personnel"]["tester_name"] == "Asha Tester"
        assert snap["personnel"]["reviewer_name"] == "Ravi Reviewer"
        assert "CONFORMING" in snap["conformity_statement"]
        assert len(snap["tests"]["weighing"]["rows"]) == 10
        assert snap["tests"]["weighing"]["rows"][0]["mpe_limit"] is not None

        # Generated PDF file starts with %PDF-
        assert bool(report.final_pdf)
        with report.final_pdf.open("rb") as fh:
            pdf_bytes = fh.read()
        assert pdf_bytes.startswith(b"%PDF-")

        # Download endpoint enforces permission and returns valid PDF
        dl_url = reverse("reports:download_pdf", args=[report.pk])
        dl_resp = client.get(dl_url)
        assert dl_resp.status_code == 200
        assert dl_resp["Content-Type"] == "application/pdf"
        assert b"".join(dl_resp.streaming_content).startswith(b"%PDF-")

        client.force_login(pdf_env["viewer_less"])
        assert client.get(dl_url).status_code == 403

        # Detail view renders test tables, digest, conformity statement, and Download PDF button
        client.force_login(pdf_env["reviewer"])
        detail_html = client.get(reverse("reports:detail", args=[report.pk])).content.decode()
        assert "Download PDF" in detail_html
        assert report.sha256_digest in detail_html
        assert "Weighing Performance Test" in detail_html
        assert "CERT-PDF-2026" in detail_html

        # Locked report cannot be modified in ORM or views
        report.test_location = "Modified"
        with pytest.raises(report_models.ApprovedReportImmutableError):
            report.save()
        with pytest.raises(report_models.ApprovedReportImmutableError):
            report.delete()
        client.force_login(pdf_env["tester"])
        assert client.get(reverse("reports:edit", args=[report.pk])).status_code == 403


@pytest.mark.django_db
class TestAutoNumberingAndAdminOnlyEdit:
    def test_auto_numbering_per_year_unique_no_duplicates(self, pdf_env):
        r1 = report_models.TestReport.objects.create(
            organization=pdf_env["org"],
            applicant=pdf_env["applicant"],
            instrument=pdf_env["inst"],
            test_start_date=date(2026, 3, 1),
            test_location="Bay 1",
            tester=pdf_env["tester"],
        )
        r2 = report_models.TestReport.objects.create(
            organization=pdf_env["org"],
            applicant=pdf_env["applicant"],
            instrument=pdf_env["inst"],
            test_start_date=date(2026, 8, 15),
            test_location="Bay 1",
            tester=pdf_env["tester"],
        )
        r_2027 = report_models.TestReport.objects.create(
            organization=pdf_env["org"],
            applicant=pdf_env["applicant"],
            instrument=pdf_env["inst"],
            test_start_date=date(2027, 1, 5),
            test_location="Bay 1",
            tester=pdf_env["tester"],
        )
        assert r1.report_no == "NAWI/2026/0001"
        assert r2.report_no == "NAWI/2026/0002"
        assert r_2027.report_no == "NAWI/2027/0001"

        # Pre-existing manual number NAWI/2026/0003 is skipped automatically (no duplicate)
        report_models.TestReport.objects.create(
            report_no="NAWI/2026/0003",
            organization=pdf_env["org"],
            applicant=pdf_env["applicant"],
            instrument=pdf_env["inst"],
            test_start_date=date(2026, 9, 1),
            test_location="Bay 1",
            tester=pdf_env["tester"],
        )
        r4 = report_models.TestReport.objects.create(
            organization=pdf_env["org"],
            applicant=pdf_env["applicant"],
            instrument=pdf_env["inst"],
            test_start_date=date(2026, 9, 2),
            test_location="Bay 1",
            tester=pdf_env["tester"],
        )
        assert r4.report_no == "NAWI/2026/0004"

        # Year sequence table enforces uniqueness
        with pytest.raises(IntegrityError), transaction.atomic():
            report_models.ReportNumberSequence.objects.create(year=2026, last_number=99)

    def test_report_no_editable_only_by_admin(self, client, pdf_env):
        # Non-admin tester submitting forged report_no still receives auto-generated number and cannot edit it
        client.force_login(pdf_env["tester"])
        client.post(
            reverse("reports:create"),
            {
                "report_no": "FORGED-BY-TESTER",
                "organization": pdf_env["org"].pk,
                "applicant": pdf_env["applicant"].pk,
                "instrument": pdf_env["inst"].pk,
                "evaluation_mode": EvaluationMode.INITIAL,
                "test_start_date": "2026-11-10",
                "test_location": "Lab A",
            },
        )
        tester_report = report_models.TestReport.objects.order_by("-id").first()
        assert tester_report.report_no == "NAWI/2026/0001"

        client.post(
            reverse("reports:edit", args=[tester_report.pk]),
            {
                "report_no": "CHANGED-BY-TESTER",
                "organization": pdf_env["org"].pk,
                "applicant": pdf_env["applicant"].pk,
                "instrument": pdf_env["inst"].pk,
                "evaluation_mode": EvaluationMode.INITIAL,
                "test_start_date": "2026-11-10",
                "test_location": "Lab B",
            },
        )
        tester_report.refresh_from_db()
        assert tester_report.report_no == "NAWI/2026/0001"
        assert tester_report.test_location == "Lab B"

        # Admin CAN specify and edit custom report_no
        client.force_login(pdf_env["admin_user"])
        client.post(
            reverse("reports:create"),
            {
                "report_no": "CUSTOM-ADM-2026",
                "organization": pdf_env["org"].pk,
                "applicant": pdf_env["applicant"].pk,
                "instrument": pdf_env["inst"].pk,
                "evaluation_mode": EvaluationMode.INITIAL,
                "test_start_date": "2026-11-10",
                "test_location": "Lab C",
            },
        )
        admin_report = report_models.TestReport.objects.get(report_no="CUSTOM-ADM-2026")
        client.post(
            reverse("reports:edit", args=[admin_report.pk]),
            {
                "report_no": "CUSTOM-ADM-2026-V2",
                "organization": pdf_env["org"].pk,
                "applicant": pdf_env["applicant"].pk,
                "instrument": pdf_env["inst"].pk,
                "evaluation_mode": EvaluationMode.INITIAL,
                "test_start_date": "2026-11-10",
                "test_location": "Lab C",
            },
        )
        admin_report.refresh_from_db()
        assert admin_report.report_no == "CUSTOM-ADM-2026-V2"
