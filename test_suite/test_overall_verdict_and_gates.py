"""Tests for mandatory TestVerdict seeding, overall_verdict rules, and submit/approve gates."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import override_settings
from django.urls import reverse

from apps.accounts.models import Organization, UserProfile
from apps.accounts.roles import assign_user_role, sync_role_groups
from apps.core.models import AccuracyClass, EvaluationMode, MassUnit, VerdictStatus
from apps.instruments.models import Applicant, Instrument
from apps.reports import models as report_models
from apps.tests.services import update_overall_report_verdict

User = get_user_model()


@pytest.fixture
def gate_env(db):
    sync_role_groups()
    org = Organization.objects.create(name="Gate Lab", code="GLAB-1", address="1 Gate Rd", country="India")
    applicant = Applicant.objects.create(name="Precision Scales", address="Zone 2")
    digital_ge_5mg = Instrument.objects.create(
        make="Mettler",
        model_name="ICS689",
        serial_no="GATE-DIG-50G",
        accuracy_class=AccuracyClass.CLASS_III,
        indication_type=Instrument.IndicationType.DIGITAL,
        unit=MassUnit.KG,
        max_capacity=Decimal("150"),
        min_capacity=Decimal("1"),
        d=Decimal("0.05"),
        e=Decimal("0.05"),
        n=3000,
    )
    digital_lt_5mg = Instrument.objects.create(
        make="Sartorius",
        model_name="Cubis-1mg",
        serial_no="GATE-DIG-1MG",
        accuracy_class=AccuracyClass.CLASS_I,
        indication_type=Instrument.IndicationType.DIGITAL,
        unit=MassUnit.G,
        max_capacity=Decimal("220"),
        min_capacity=Decimal("0.1"),
        d=Decimal("0.001"),
        e=Decimal("0.001"),
        n=220000,
    )
    analogue_inst = Instrument.objects.create(
        make="Toledo",
        model_name="DialScale",
        serial_no="GATE-ANA-1",
        accuracy_class=AccuracyClass.CLASS_III,
        indication_type=Instrument.IndicationType.ANALOGUE,
        unit=MassUnit.KG,
        max_capacity=Decimal("100"),
        min_capacity=Decimal("1"),
        d=Decimal("0.05"),
        e=Decimal("0.05"),
        n=2000,
    )
    tester = User.objects.create_user(username="gate_tester", password="pw")
    reviewer = User.objects.create_user(username="gate_reviewer", password="pw")
    assign_user_role(tester, UserProfile.Role.TESTER, organization=org)
    assign_user_role(reviewer, UserProfile.Role.REVIEWER, organization=org)
    return {
        "org": org,
        "applicant": applicant,
        "digital_ge_5mg": digital_ge_5mg,
        "digital_lt_5mg": digital_lt_5mg,
        "analogue_inst": analogue_inst,
        "tester": tester,
        "reviewer": reviewer,
    }


def _create_report(gate_env, report_no: str, inst: Instrument, mode: str) -> report_models.TestReport:
    return report_models.TestReport.objects.create(
        report_no=report_no,
        organization=gate_env["org"],
        applicant=gate_env["applicant"],
        instrument=inst,
        evaluation_mode=mode,
        test_start_date=date(2026, 11, 20),
        test_location="Bay 3",
        tester=gate_env["tester"],
    )


@pytest.mark.django_db
class TestMandatoryVerdictSeedingAndOverall:
    def test_report_creation_seeds_mandatory_verdicts_and_discrimination_applicability(self, gate_env):
        # 1. Digital with d >= 5 mg in TYPE_EVAL -> all 6 core mandatory INCOMPLETE;
        # SENSITIVITY is NA; extended unimplemented tests are NA with "Not implemented" remarks.
        r_type = _create_report(gate_env, "R76-2026-SEED-1", gate_env["digital_ge_5mg"], EvaluationMode.TYPE_EVAL)
        verdicts = {v.test_code: v for v in r_type.verdicts.all()}
        assert set(verdicts.keys()) == set(report_models.ALL_SEEDED_REPORT_TEST_CODES)
        for code in report_models.MANDATORY_REPORT_TEST_CODES:
            assert verdicts[code].status == VerdictStatus.INCOMPLETE
            assert verdicts[code].is_applicable is True
        assert verdicts[report_models.TestVerdict.TestCode.SENSITIVITY].status == VerdictStatus.NA
        assert verdicts[report_models.TestVerdict.TestCode.SENSITIVITY].is_applicable is False
        for code in report_models.UNIMPLEMENTED_TEST_REMARKS:
            assert verdicts[code].status == VerdictStatus.NA
            assert verdicts[code].is_applicable is False
            assert "Not implemented" in verdicts[code].remarks
        assert r_type.overall_verdict == VerdictStatus.INCOMPLETE

        # 2. Digital with d >= 5 mg in INITIAL -> DISCRIMINATION is NA
        r_init = _create_report(gate_env, "R76-2026-SEED-2", gate_env["digital_ge_5mg"], EvaluationMode.INITIAL)
        v_init = {v.test_code: v for v in r_init.verdicts.all()}
        assert v_init[report_models.TestVerdict.TestCode.DISCRIMINATION].status == VerdictStatus.NA
        assert v_init[report_models.TestVerdict.TestCode.DISCRIMINATION].is_applicable is False
        assert v_init[report_models.TestVerdict.TestCode.WEIGHING].status == VerdictStatus.INCOMPLETE

        # 3. Digital with d = 1 mg (< 5 mg) even in TYPE_EVAL -> DISCRIMINATION is NA
        r_micro = _create_report(gate_env, "R76-2026-SEED-3", gate_env["digital_lt_5mg"], EvaluationMode.TYPE_EVAL)
        disc_micro = r_micro.verdicts.get(test_code=report_models.TestVerdict.TestCode.DISCRIMINATION)
        assert disc_micro.status == VerdictStatus.NA
        assert disc_micro.is_applicable is False

        # 4. Analogue in INITIAL -> DISCRIMINATION applies (INCOMPLETE)
        r_ana = _create_report(gate_env, "R76-2026-SEED-4", gate_env["analogue_inst"], EvaluationMode.INITIAL)
        disc_ana = r_ana.verdicts.get(test_code=report_models.TestVerdict.TestCode.DISCRIMINATION)
        assert disc_ana.status == VerdictStatus.INCOMPLETE
        assert disc_ana.is_applicable is True

    def test_overall_verdict_requires_all_applicable_tests_and_prioritizes_fail(self, gate_env):
        report = _create_report(gate_env, "R76-2026-OV-1", gate_env["digital_ge_5mg"], EvaluationMode.INITIAL)

        # Completing only 1 test as PASS must keep overall_verdict as INCOMPLETE
        report.verdicts.filter(test_code=report_models.TestVerdict.TestCode.WEIGHING).update(
            status=VerdictStatus.PASS
        )
        assert update_overall_report_verdict(report) == VerdictStatus.INCOMPLETE

        # Any FAIL overrides INCOMPLETE -> overall_verdict is FAIL
        report.verdicts.filter(test_code=report_models.TestVerdict.TestCode.ZERO_SETTING).update(
            status=VerdictStatus.FAIL
        )
        assert update_overall_report_verdict(report) == VerdictStatus.FAIL

        # Fixing that test and completing all other applicable tests (DISCRIMINATION stays NA) -> PASS
        report.verdicts.filter(is_applicable=True).update(status=VerdictStatus.PASS)
        assert update_overall_report_verdict(report) == VerdictStatus.PASS


@pytest.mark.django_db
class TestSubmitAndApproveVerdictGates:
    def test_submit_refuses_incomplete_report_with_message_via_detail_and_wizard(self, client, gate_env):
        report = _create_report(gate_env, "R76-2026-SUB-INC", gate_env["digital_ge_5mg"], EvaluationMode.TYPE_EVAL)
        # Only one test done -> still INCOMPLETE overall
        report.verdicts.filter(test_code=report_models.TestVerdict.TestCode.WEIGHING).update(
            status=VerdictStatus.PASS
        )

        client.force_login(gate_env["tester"])
        resp = client.post(reverse("reports:submit", args=[report.pk]), follow=True)
        assert resp.status_code == 200
        report.refresh_from_db()
        assert report.status == report_models.TestReport.WorkflowStatus.DRAFT
        msgs = [m.message for m in get_messages(resp.wsgi_request)]
        assert any("INCOMPLETE" in msg for msg in msgs)
        assert "Cannot submit report" in resp.content.decode()

        # Wizard step 7 submit also refuses INCOMPLETE report with message
        wiz_resp = client.post(reverse("tests:wizard_step7", args=[report.pk]), follow=True)
        assert wiz_resp.status_code == 200
        report.refresh_from_db()
        assert report.status == report_models.TestReport.WorkflowStatus.DRAFT
        assert any("INCOMPLETE" in m.message for m in get_messages(wiz_resp.wsgi_request))

    def test_submit_allows_fail_by_default_and_refuses_when_setting_disabled(self, client, gate_env):
        report = _create_report(gate_env, "R76-2026-SUB-FAIL", gate_env["digital_ge_5mg"], EvaluationMode.INITIAL)
        report.verdicts.filter(is_applicable=True).update(status=VerdictStatus.PASS)
        report.verdicts.filter(test_code=report_models.TestVerdict.TestCode.ECCENTRICITY).update(
            status=VerdictStatus.FAIL
        )
        update_overall_report_verdict(report)
        assert report.overall_verdict == VerdictStatus.FAIL

        client.force_login(gate_env["tester"])

        # When setting disables failed submission, refuse with user-facing message
        with override_settings(ALLOW_SUBMIT_FAILED_REPORT=False):
            blocked_resp = client.post(reverse("reports:submit", args=[report.pk]), follow=True)
            assert blocked_resp.status_code == 200
            report.refresh_from_db()
            assert report.status == report_models.TestReport.WorkflowStatus.DRAFT
            msgs = [m.message for m in get_messages(blocked_resp.wsgi_request)]
            assert any("FAIL" in msg for msg in msgs)

        # Default (ALLOW_SUBMIT_FAILED_REPORT=True): tester can submit FAIL report for non-conforming review
        ok_resp = client.post(reverse("reports:submit", args=[report.pk]))
        assert ok_resp.status_code == 302
        report.refresh_from_db()
        assert report.status == report_models.TestReport.WorkflowStatus.SUBMITTED

    def test_approve_refuses_incomplete_and_allows_pass_and_fail(self, client, gate_env):
        # Submitted report with incomplete tests (e.g., created directly or stale) must be refused
        inc_report = report_models.TestReport.objects.create(
            report_no="R76-2026-APP-INC",
            organization=gate_env["org"],
            applicant=gate_env["applicant"],
            instrument=gate_env["digital_ge_5mg"],
            evaluation_mode=EvaluationMode.TYPE_EVAL,
            test_start_date=date(2026, 11, 20),
            test_location="Bay 3",
            tester=gate_env["tester"],
            status=report_models.TestReport.WorkflowStatus.SUBMITTED,
        )
        inc_report.verdicts.filter(test_code=report_models.TestVerdict.TestCode.WEIGHING).update(
            status=VerdictStatus.PASS
        )

        client.force_login(gate_env["reviewer"])
        inc_resp = client.post(reverse("reports:approve", args=[inc_report.pk]), follow=True)
        assert inc_resp.status_code == 200
        inc_report.refresh_from_db()
        assert inc_report.status == report_models.TestReport.WorkflowStatus.SUBMITTED
        assert inc_report.is_locked is False
        assert any("INCOMPLETE" in m.message for m in get_messages(inc_resp.wsgi_request))

        # Submitted FAIL report CAN be approved as a "Not conforming" report
        fail_report = _create_report(gate_env, "R76-2026-APP-FAIL", gate_env["digital_ge_5mg"], EvaluationMode.INITIAL)
        fail_report.verdicts.filter(is_applicable=True).update(status=VerdictStatus.PASS)
        fail_report.verdicts.filter(test_code=report_models.TestVerdict.TestCode.WEIGHING).update(
            status=VerdictStatus.FAIL
        )
        update_overall_report_verdict(fail_report)
        fail_report.status = report_models.TestReport.WorkflowStatus.SUBMITTED
        fail_report.save(update_fields=["status"])

        fail_app_resp = client.post(reverse("reports:approve", args=[fail_report.pk]))
        assert fail_app_resp.status_code == 302
        fail_report.refresh_from_db()
        assert fail_report.status == report_models.TestReport.WorkflowStatus.APPROVED
        assert fail_report.overall_verdict == VerdictStatus.FAIL

        # Submitted PASS report CAN be approved cleanly
        pass_report = _create_report(gate_env, "R76-2026-APP-PASS", gate_env["digital_ge_5mg"], EvaluationMode.INITIAL)
        pass_report.verdicts.filter(is_applicable=True).update(status=VerdictStatus.PASS)
        update_overall_report_verdict(pass_report)
        pass_report.status = report_models.TestReport.WorkflowStatus.SUBMITTED
        pass_report.save(update_fields=["status"])

        pass_app_resp = client.post(reverse("reports:approve", args=[pass_report.pk]))
        assert pass_app_resp.status_code == 302
        pass_report.refresh_from_db()
        assert pass_report.status == report_models.TestReport.WorkflowStatus.APPROVED
        assert pass_report.overall_verdict == VerdictStatus.PASS
