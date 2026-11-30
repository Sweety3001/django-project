"""End-to-end tests for the 7-step OIML R 76-2 test session wizard and live previews."""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.accounts.models import Organization, UserProfile
from apps.accounts.roles import assign_user_role, sync_role_groups
from apps.core.models import AccuracyClass, EvaluationMode, MassUnit, VerdictStatus
from apps.instruments.models import Applicant, Instrument
from apps.reports import models as report_models
from apps.standards.models import ReferenceStandard
from apps.tests.models import (
    SensitivityRow,
    SensitivityTest,
    TareTest,
    WeighingLoadRow,
    WeighingPerformanceTest,
    ZeroSettingRow,
    ZeroSettingTest,
)
from apps.tests.services import (
    evaluate_and_save_sensitivity,
    evaluate_and_save_weighing,
    evaluate_and_save_zero_and_tare,
)
from oiml.loads import propose_weighing_schedule

User = get_user_model()


@pytest.fixture
def wizard_env(db):
    sync_role_groups()
    org = Organization.objects.create(name="Wizard Lab", code="WLAB-1", address="1 Lab St", country="India")
    applicant = Applicant.objects.create(name="WeighTech", address="Tech Zone")
    inst = Instrument.objects.create(
        make="Mettler",
        model_name="ICS429",
        serial_no="WIZ-100",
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
        identifier="WSET-WIZ",
        description="M1 Weight Set",
        weight_class=ReferenceStandard.WeightClass.M1,
        nominal_range_desc="1 kg - 20 kg",
        certificate_no="CERT-WIZ-1",
        calibration_date=date(2026, 1, 1),
        expiry_date=date(2027, 12, 31),
    )
    tester = User.objects.create_user(username="wiz_tester", password="pw")
    reviewer = User.objects.create_user(username="wiz_reviewer", password="pw")
    assign_user_role(tester, UserProfile.Role.TESTER, organization=org)
    assign_user_role(reviewer, UserProfile.Role.REVIEWER, organization=org)
    return {
        "org": org,
        "applicant": applicant,
        "inst": inst,
        "std": std,
        "tester": tester,
        "reviewer": reviewer,
    }


def _mgmt(prefix: str, total: int, initial: int = 0) -> dict[str, str]:
    return {
        f"{prefix}-TOTAL_FORMS": str(total),
        f"{prefix}-INITIAL_FORMS": str(initial),
        f"{prefix}-MIN_NUM_FORMS": "0",
        f"{prefix}-MAX_NUM_FORMS": "1000",
    }


@pytest.mark.django_db
class TestSevenStepWizardFlow:
    def test_full_7_step_wizard_computes_oiml_and_submits(self, client, wizard_env):
        client.force_login(wizard_env["tester"])
        inst = wizard_env["inst"]

        # Instrument info JSON endpoint
        info_resp = client.get(
            reverse("tests:instrument_info", args=[inst.pk]) + "?evaluation_mode=INITIAL"
        )
        assert info_resp.status_code == 200
        info = info_resp.json()
        assert info["n"] == 3000
        assert info["mpe_at_min"] == "0.025"
        assert info["mpe_at_max"] == "0.075"

        # Step 1: Create report session with reference standard
        assert client.get(reverse("tests:wizard_start")).status_code == 200
        s1_resp = client.post(
            reverse("tests:wizard_start"),
            {
                "organization": wizard_env["org"].pk,
                "applicant": wizard_env["applicant"].pk,
                "instrument": inst.pk,
                "reference_standards": [wizard_env["std"].pk],
                "evaluation_mode": EvaluationMode.INITIAL,
                "test_start_date": "2026-11-15",
                "test_location": "Lab A",
                "ambient_temp_start_c": "22.00",
                "rel_humidity_start_pct": "50.00",
            },
        )
        assert s1_resp.status_code == 302
        report = report_models.TestReport.objects.order_by("-id").first()
        assert report.report_no == "NAWI/2026/0001"
        assert report.standard_links.count() == 1
        assert reverse("tests:wizard_step2", args=[report.pk]) in s1_resp["Location"]

        # Step 2: Zero-setting & Tare
        assert client.get(reverse("tests:wizard_step2", args=[report.pk])).status_code == 200
        tare_loads = [Decimal("1"), Decimal("10"), Decimal("25"), Decimal("50"), Decimal("80")]
        s2_data = {
            "zero_hdr-zero_device_type": "SEMI_AUTO",
            **_mgmt("zero", 1),
            "zero-0-check_type": "ACCURACY",
            "zero-0-preload_L": "0",
            "zero-0-indication_I": "0.00",
            "zero-0-delta_L": "0.020",  # E0 = 0 + 0.025 - 0.020 = 0.005 <= 0.0125 -> PASS
            "tare_hdr-tare_device_type": "SUBTRACTIVE",
            "tare_hdr-tare_setting_load_T": "20",
            "tare_hdr-tare_setting_indication_I": "0.00",
            "tare_hdr-tare_setting_delta_L": "0.020",  # ET = 0.005 <= 0.0125 -> PASS
            **_mgmt("tare", 5),
        }
        for i, nl in enumerate(tare_loads):
            s2_data.update(
                {
                    f"tare-{i}-tare_value_T": "20",
                    f"tare-{i}-direction": "ASC",
                    f"tare-{i}-step_order": str(i + 1),
                    f"tare-{i}-load_L": str(nl),
                    f"tare-{i}-indication_I": str(nl),
                }
            )
        s2_resp = client.post(reverse("tests:wizard_step2", args=[report.pk]), s2_data)
        assert s2_resp.status_code == 302
        assert report.zero_setting_test.verdict == VerdictStatus.PASS
        assert report.tare_test.verdict == VerdictStatus.PASS

        # Step 3: Weighing performance with dynamic formset rows (5 ASC + 5 DESC)
        assert client.get(reverse("tests:wizard_step3", args=[report.pk])).status_code == 200
        w_loads = [Decimal("1"), Decimal("25"), Decimal("50"), Decimal("100"), Decimal("150")]
        s3_data = {
            "hdr-ambient_temp_c": "22.00",
            "hdr-initial_zero_E0": "0",
            **_mgmt("weighing", 10),
        }
        idx = 0
        for step, lv in enumerate(w_loads, start=1):
            s3_data.update(
                {
                    f"weighing-{idx}-step_order": str(step),
                    f"weighing-{idx}-direction": "ASC",
                    f"weighing-{idx}-load_L": str(lv),
                    f"weighing-{idx}-indication_I": str(lv),
                }
            )
            idx += 1
        for step, lv in enumerate(reversed(w_loads), start=1):
            s3_data.update(
                {
                    f"weighing-{idx}-step_order": str(step),
                    f"weighing-{idx}-direction": "DESC",
                    f"weighing-{idx}-load_L": str(lv),
                    f"weighing-{idx}-indication_I": str(lv),
                }
            )
            idx += 1
        s3_resp = client.post(reverse("tests:wizard_step3", args=[report.pk]), s3_data)
        assert s3_resp.status_code == 302
        assert report.weighing_test.verdict == VerdictStatus.PASS
        assert report.weighing_test.rows.count() == 10

        # Step 4: Eccentricity (Center + 4 quadrants @ 50 kg)
        assert client.get(reverse("tests:wizard_step4", args=[report.pk])).status_code == 200
        ecc_positions = [("CENTER", "Center"), ("POS_1", "P1"), ("POS_2", "P2"), ("POS_3", "P3"), ("POS_4", "P4")]
        s4_data = {
            "hdr-test_load_L": "50",
            "hdr-initial_zero_E0": "0",
            "hdr-receptor_geometry": "4 quadrants",
            **_mgmt("ecc", 5),
        }
        for i, (code, label) in enumerate(ecc_positions):
            s4_data.update(
                {
                    f"ecc-{i}-position_code": code,
                    f"ecc-{i}-position_label": label,
                    f"ecc-{i}-load_L": "50",
                    f"ecc-{i}-indication_I": "50.00",
                }
            )
        s4_resp = client.post(reverse("tests:wizard_step4", args=[report.pk]), s4_data)
        assert s4_resp.status_code == 302
        assert report.eccentricity_test.verdict == VerdictStatus.PASS

        # Step 5: Repeatability (INITIAL Class III -> 3 repeats per series)
        assert client.get(reverse("tests:wizard_step5", args=[report.pk])).status_code == 200
        s5_data = {**_mgmt("rep", 6)}
        r_idx = 0
        for label, load_val in (("SERIES_50_PCT", "75"), ("SERIES_HIGH", "120")):
            for run in range(1, 4):
                s5_data.update(
                    {
                        f"rep-{r_idx}-series_label": label,
                        f"rep-{r_idx}-run_number": str(run),
                        f"rep-{r_idx}-load_L": load_val,
                        f"rep-{r_idx}-indication_I": load_val,
                        f"rep-{r_idx}-zero_error_E0": "0",
                    }
                )
                r_idx += 1
        s5_resp = client.post(reverse("tests:wizard_step5", args=[report.pk]), s5_data)
        assert s5_resp.status_code == 302
        assert report.repeatability_test.verdict == VerdictStatus.PASS

        # Step 6: Discrimination (3 base loads, digital 1.4*0.05 = 0.07 -> +0.05 step)
        assert client.get(reverse("tests:wizard_step6", args=[report.pk])).status_code == 200
        s6_data = {**_mgmt("disc", 3)}
        for i, bl in enumerate(("1", "75", "150")):
            after = str(Decimal(bl) + Decimal("0.05"))
            s6_data.update(
                {
                    f"disc-{i}-base_load_L": bl,
                    f"disc-{i}-extra_load_added": "0.07",
                    f"disc-{i}-indication_before_I": bl,
                    f"disc-{i}-indication_after_I": after,
                }
            )
        s6_resp = client.post(reverse("tests:wizard_step6", args=[report.pk]), s6_data)
        assert s6_resp.status_code == 302
        assert report.discrimination_test.verdict == VerdictStatus.PASS

        # Step 7: Review shows PASS and submitting locks wizard
        s7_get = client.get(reverse("tests:wizard_step7", args=[report.pk]))
        assert s7_get.status_code == 200
        report.refresh_from_db()
        assert report.overall_verdict == VerdictStatus.PASS

        s7_post = client.post(reverse("tests:wizard_step7", args=[report.pk]))
        assert s7_post.status_code == 302
        report.refresh_from_db()
        assert report.status == report_models.TestReport.WorkflowStatus.SUBMITTED

        # Wizard steps are now locked (403)
        assert client.get(reverse("tests:wizard_step3", args=[report.pk])).status_code == 403


@pytest.mark.django_db
class TestWizardLivePreviewEndpoints:
    def test_live_preview_computes_errors_mpe_spread_and_blocks_reviewer(self, client, wizard_env):
        report = report_models.TestReport.objects.create(
            report_no="R76-2026-PREV-1",
            organization=wizard_env["org"],
            applicant=wizard_env["applicant"],
            instrument=wizard_env["inst"],
            evaluation_mode=EvaluationMode.INITIAL,
            test_start_date=date(2026, 11, 15),
            test_location="Lab A",
            tester=wizard_env["tester"],
        )

        # Reviewer cannot call tester preview endpoint
        client.force_login(wizard_env["reviewer"])
        r_resp = client.post(
            reverse("tests:wizard_preview", args=[report.pk, "weighing"]),
            data=json.dumps({"rows": []}),
            content_type="application/json",
        )
        assert r_resp.status_code == 403

        # Tester gets live weighing error + FAIL verdict via oiml/
        client.force_login(wizard_env["tester"])
        w_resp = client.post(
            reverse("tests:wizard_preview", args=[report.pk, "weighing"]),
            data=json.dumps(
                {
                    "initial_zero_E0": "0",
                    "rows": [
                        {"load_L": "20", "indication_I": "20.02", "delta_L": "0.002"},  # Ec=+0.043 > 0.025 -> FAIL
                        {"load_L": "50", "indication_I": "50.00"},  # E=0 <= 0.050 -> PASS
                    ],
                }
            ),
            content_type="application/json",
        )
        assert w_resp.status_code == 200
        w_data = w_resp.json()
        assert w_data["rows"][0]["status"] == "FAIL"
        assert w_data["rows"][0]["mpe_limit"] == "0.025"
        assert w_data["rows"][1]["status"] == "PASS"
        assert w_data["summary"]["verdict"] == "FAIL"

        # Repeatability live preview computes per-series spread
        rep_resp = client.post(
            reverse("tests:wizard_preview", args=[report.pk, "repeatability"]),
            data=json.dumps(
                {
                    "rows": [
                        {"series_label": "S1", "load_L": "120", "indication_I": "120.00"},
                        {"series_label": "S1", "load_L": "120", "indication_I": "120.05"},
                        {"series_label": "S1", "load_L": "120", "indication_I": "120.10"},  # spread=0.10 > 0.075 -> FAIL
                    ]
                }
            ),
            content_type="application/json",
        )
        assert rep_resp.status_code == 200
        rep_data = rep_resp.json()
        assert Decimal(rep_data["series"]["S1"]["spread"]) == Decimal("0.10")
        assert rep_data["series"]["S1"]["is_pass"] is False

        # Discrimination live preview
        disc_resp = client.post(
            reverse("tests:wizard_preview", args=[report.pk, "discrimination"]),
            data=json.dumps(
                {
                    "rows": [
                        {
                            "base_load_L": "10",
                            "extra_load_added": "0.07",
                            "indication_before_I": "10.00",
                            "indication_after_I": "10.05",
                        }
                    ]
                }
            ),
            content_type="application/json",
        )
        assert disc_resp.status_code == 200
        assert disc_resp.json()["rows"][0]["status"] == "PASS"

    def test_step3_prepopulates_proposed_oiml_loads_and_propose_endpoint(self, client, wizard_env):
        report = report_models.TestReport.objects.create(
            report_no="R76-2026-PROP-1",
            organization=wizard_env["org"],
            applicant=wizard_env["applicant"],
            instrument=wizard_env["inst"],  # Class III: Min=1, Max=150, e=0.05 -> 500e=25, 1/2Max=75, 2000e=100
            evaluation_mode=EvaluationMode.TYPE_EVAL,
            test_start_date=date(2026, 11, 15),
            test_location="Lab A",
            tester=wizard_env["tester"],
        )

        # Reviewer cannot access propose-loads endpoint
        client.force_login(wizard_env["reviewer"])
        assert client.get(reverse("tests:wizard_propose_loads", args=[report.pk])).status_code == 403

        # Tester gets Step 3 pre-filled with 20 proposed rows (10 ASC + 10 DESC)
        client.force_login(wizard_env["tester"])
        s3_get = client.get(reverse("tests:wizard_step3", args=[report.pk]))
        assert s3_get.status_code == 200
        formset = s3_get.context["formset"]
        assert formset.total_form_count() == 20
        asc_loads = [
            Decimal(f.initial["load_L"]) for f in formset.forms if f.initial.get("direction") == "ASC"
        ]
        for expected in (Decimal("1"), Decimal("25"), Decimal("75"), Decimal("100"), Decimal("150")):
            assert expected in asc_loads

        # JSON propose-loads endpoint returns 10-step ASC/DESC schedule and custom 5-step ASC-only schedule
        prop_resp = client.get(reverse("tests:wizard_propose_loads", args=[report.pk]) + "?steps=10")
        assert prop_resp.status_code == 200
        prop_data = prop_resp.json()
        assert len(prop_data["rows"]) == 20
        labels_by_load = {r["load_L"]: r["label"] for r in prop_data["rows"] if r["direction"] == "ASC"}
        assert labels_by_load["1"] == "Min"
        assert "500e" in labels_by_load["25"]
        assert "1/2 Max" in labels_by_load["75"]
        assert "2000e" in labels_by_load["100"]
        assert labels_by_load["150"] == "Max"

        prop_5 = client.get(reverse("tests:wizard_propose_loads", args=[report.pk]) + "?steps=5&desc=0")
        assert prop_5.status_code == 200
        assert len(prop_5.json()["rows"]) == 5


@pytest.mark.django_db
class TestWeighingCompletenessRules:
    def _create_report(self, wizard_env, report_no: str, mode: str, inst: Instrument | None = None):
        return report_models.TestReport.objects.create(
            report_no=report_no,
            organization=wizard_env["org"],
            applicant=wizard_env["applicant"],
            instrument=inst or wizard_env["inst"],
            evaluation_mode=mode,
            test_start_date=date(2026, 11, 15),
            test_location="Lab A",
            tester=wizard_env["tester"],
        )

    def test_loads_5_to_50_kg_on_150kg_instrument_marked_incomplete(self, wizard_env):
        report = self._create_report(wizard_env, "R76-2026-W-INC-1", EvaluationMode.INITIAL)
        wt = WeighingPerformanceTest.objects.create(report=report, initial_zero_E0=Decimal("0"))
        partial_loads = [Decimal("5"), Decimal("10"), Decimal("20"), Decimal("35"), Decimal("50")]
        for step, lv in enumerate(partial_loads, start=1):
            WeighingLoadRow.objects.create(
                test=wt, step_order=step, direction="ASC", load_L=lv, indication_I=lv
            )
        for step, lv in enumerate(reversed(partial_loads), start=1):
            WeighingLoadRow.objects.create(
                test=wt, step_order=step, direction="DESC", load_L=lv, indication_I=lv
            )

        evaluate_and_save_weighing(report, wt)
        wt.refresh_from_db()
        assert wt.verdict == VerdictStatus.INCOMPLETE
        tv = report.verdicts.get(test_code=report_models.TestVerdict.TestCode.WEIGHING)
        assert tv.status == VerdictStatus.INCOMPLETE
        assert "Max" in tv.remarks
        assert "Min" in tv.remarks

    def test_full_proposed_schedule_passes_type_eval_and_sub_100mg_skips_min(self, wizard_env):
        inst = wizard_env["inst"]  # 1 kg - 150 kg, Class III
        report = self._create_report(wizard_env, "R76-2026-W-FULL-1", EvaluationMode.TYPE_EVAL, inst=inst)
        wt = WeighingPerformanceTest.objects.create(report=report, initial_zero_E0=Decimal("0"))
        schedule = propose_weighing_schedule(
            max_capacity=inst.max_capacity,
            min_capacity=inst.min_capacity,
            e=inst.e,
            accuracy_class=inst.accuracy_class,
            num_steps=10,
            include_descending=True,
        )
        for item in schedule:
            WeighingLoadRow.objects.create(
                test=wt,
                step_order=item.step_order,
                direction=item.direction,
                load_L=item.load_L,
                indication_I=item.load_L,
            )

        evaluate_and_save_weighing(report, wt)
        wt.refresh_from_db()
        assert wt.verdict == VerdictStatus.PASS

        # Class I with Min = 0.01 g (< 100 mg) passes without testing Min itself
        micro_inst = Instrument.objects.create(
            make="Sartorius",
            model_name="Cubis-I",
            serial_no="MICRO-001",
            accuracy_class=AccuracyClass.CLASS_I,
            indication_type=Instrument.IndicationType.DIGITAL,
            unit=MassUnit.G,
            max_capacity=Decimal("220"),
            min_capacity=Decimal("0.01"),
            d=Decimal("0.0001"),
            e=Decimal("0.001"),
            n=220000,
            has_auxiliary_device=True,
        )
        micro_report = self._create_report(
            wizard_env, "R76-2026-W-MICRO-1", EvaluationMode.INITIAL, inst=micro_inst
        )
        wt_micro = WeighingPerformanceTest.objects.create(report=micro_report, initial_zero_E0=Decimal("0"))
        loads_no_min = [Decimal("1"), Decimal("50"), Decimal("100"), Decimal("150"), Decimal("220")]
        for step, lv in enumerate(loads_no_min, start=1):
            WeighingLoadRow.objects.create(
                test=wt_micro, step_order=step, direction="ASC", load_L=lv, indication_I=lv
            )
        for step, lv in enumerate(reversed(loads_no_min), start=1):
            WeighingLoadRow.objects.create(
                test=wt_micro, step_order=step, direction="DESC", load_L=lv, indication_I=lv
            )

        evaluate_and_save_weighing(micro_report, wt_micro)
        wt_micro.refresh_from_db()
        assert wt_micro.verdict == VerdictStatus.PASS

    def test_zero_and_tare_service_uses_oiml_limits_and_mechanical_digital_flag(self, client, wizard_env):
        # Class II instrument with auxiliary device: e=0.01 g, d=0.001 g -> zero & tare limits must be 0.25*e = 0.0025 g
        aux_inst = Instrument.objects.create(
            make="Sartorius",
            model_name="Entris-Aux",
            serial_no="AUX-TARE-1",
            accuracy_class=AccuracyClass.CLASS_II,
            indication_type=Instrument.IndicationType.DIGITAL,
            unit=MassUnit.G,
            max_capacity=Decimal("200"),
            min_capacity=Decimal("0.02"),
            d=Decimal("0.001"),
            e=Decimal("0.01"),
            n=20000,
            has_auxiliary_device=True,
            is_mechanical_digital=False,
        )
        r_aux = self._create_report(wizard_env, "R76-2026-AUX-ZT", EvaluationMode.INITIAL, inst=aux_inst)
        zt_aux = ZeroSettingTest.objects.create(report=r_aux)
        z_row = ZeroSettingRow.objects.create(test=zt_aux, preload_L=Decimal("0"), indication_I=Decimal("0.002"))
        tt_aux = TareTest.objects.create(report=r_aux)
        evaluate_and_save_zero_and_tare(
            r_aux,
            zt_aux,
            tt_aux,
            {"tare_load_T": Decimal("10"), "indication_I": Decimal("0.002"), "delta_L": None},
        )
        z_row.refresh_from_db()
        tt_aux.refresh_from_db()
        assert z_row.max_allowed_error == Decimal("0.0025")
        assert z_row.is_pass is True
        assert tt_aux.tare_setting_limit == Decimal("0.0025")
        assert tt_aux.tare_setting_pass is True

        # Mechanical instrument with digital indication: zero limit 0.25*e (0.0125), tare limit 0.5*d (0.025)
        mech_inst = Instrument.objects.create(
            make="Avery",
            model_name="MechDig",
            serial_no="MECH-DIG-1",
            accuracy_class=AccuracyClass.CLASS_III,
            indication_type=Instrument.IndicationType.DIGITAL,
            unit=MassUnit.KG,
            max_capacity=Decimal("150"),
            min_capacity=Decimal("1"),
            d=Decimal("0.05"),
            e=Decimal("0.05"),
            n=3000,
            is_mechanical_digital=True,
        )
        r_mech = self._create_report(wizard_env, "R76-2026-MECH-ZT", EvaluationMode.INITIAL, inst=mech_inst)
        zt_mech = ZeroSettingTest.objects.create(report=r_mech)
        z_row_m = ZeroSettingRow.objects.create(test=zt_mech, preload_L=Decimal("0"), indication_I=Decimal("0.020"))
        tt_mech = TareTest.objects.create(report=r_mech)
        evaluate_and_save_zero_and_tare(
            r_mech,
            zt_mech,
            tt_mech,
            {"tare_load_T": Decimal("20"), "indication_I": Decimal("0.020"), "delta_L": None},
        )
        z_row_m.refresh_from_db()
        tt_mech.refresh_from_db()
        assert z_row_m.max_allowed_error == Decimal("0.0125")
        assert z_row_m.is_pass is False
        assert tt_mech.tare_setting_limit == Decimal("0.025")
        assert tt_mech.tare_setting_pass is True

        # Live preview endpoint exposes both zero limit and tare_limit from oiml/
        client.force_login(wizard_env["tester"])
        prev_resp = client.post(
            reverse("tests:wizard_preview", args=[r_mech.pk, "zero_tare"]),
            data=json.dumps({"zero_rows": [{"preload_L": "0", "indication_I": "0.020"}], "tare_rows": []}),
            content_type="application/json",
        )
        assert prev_resp.status_code == 200
        pdata = prev_resp.json()
        assert pdata["limit"] == "0.0125"
        assert pdata["tare_limit"] == "0.025"


@pytest.mark.django_db
class TestSensitivityWizardAndUnimplementedScope:
    def test_sensitivity_step_only_for_non_self_indicating_and_unimplemented_notice(self, client, wizard_env):
        client.force_login(wizard_env["tester"])

        # Digital report hides Sensitivity step and blocks direct access (403)
        digital_report = report_models.TestReport.objects.create(
            organization=wizard_env["org"],
            applicant=wizard_env["applicant"],
            instrument=wizard_env["inst"],
            evaluation_mode=EvaluationMode.INITIAL,
            test_start_date=date(2026, 11, 20),
            test_location="Bay 1",
            tester=wizard_env["tester"],
        )
        assert client.get(reverse("tests:wizard_sensitivity", args=[digital_report.pk])).status_code == 403
        step6_html = client.get(reverse("tests:wizard_step6", args=[digital_report.pk])).content.decode()
        assert "6b. Sensitivity" not in step6_html

        # Non-self-indicating instrument exposes Sensitivity step and seeds SENSITIVITY=INCOMPLETE
        beam_inst = Instrument.objects.create(
            make="Salter",
            model_name="Beam-50",
            serial_no="NS-BEAM-01",
            accuracy_class=AccuracyClass.CLASS_III,
            indication_type=Instrument.IndicationType.NON_SELF,
            unit=MassUnit.KG,
            max_capacity=Decimal("50"),
            min_capacity=Decimal("1"),
            d=Decimal("0.05"),
            e=Decimal("0.05"),
            n=1000,
        )
        ns_report = report_models.TestReport.objects.create(
            organization=wizard_env["org"],
            applicant=wizard_env["applicant"],
            instrument=beam_inst,
            evaluation_mode=EvaluationMode.INITIAL,
            test_start_date=date(2026, 11, 20),
            test_location="Bay 2",
            tester=wizard_env["tester"],
        )
        sens_verdict = ns_report.verdicts.get(test_code=report_models.TestVerdict.TestCode.SENSITIVITY)
        assert sens_verdict.is_applicable is True
        assert sens_verdict.status == VerdictStatus.INCOMPLETE

        # Step 6 GET shows Sensitivity tab; POST redirects to Sensitivity step
        ns_s6_get = client.get(reverse("tests:wizard_step6", args=[ns_report.pk]))
        assert ns_s6_get.status_code == 200
        assert "6b. Sensitivity" in ns_s6_get.content.decode()

        ns_s6_post = client.post(
            reverse("tests:wizard_step6", args=[ns_report.pk]),
            {
                **_mgmt("disc", 3),
                "disc-0-base_load_L": "1",
                "disc-0-extra_load_added": "0.010",
                "disc-0-indication_before_I": "",
                "disc-0-indication_after_I": "",
                "disc-0-displacement_mm": "1.2",
                "disc-1-base_load_L": "25",
                "disc-1-extra_load_added": "0.010",
                "disc-1-displacement_mm": "1.2",
                "disc-2-base_load_L": "50",
                "disc-2-extra_load_added": "0.020",
                "disc-2-displacement_mm": "1.2",
                "action": "next",
            },
        )
        assert ns_s6_post.status_code == 302
        assert reverse("tests:wizard_sensitivity", args=[ns_report.pk]) in ns_s6_post["Location"]

        # Sensitivity GET prefills 0 and Max rows
        sens_get = client.get(reverse("tests:wizard_sensitivity", args=[ns_report.pk]))
        assert sens_get.status_code == 200
        assert sens_get.context["formset"].total_form_count() == 2

        # Live preview computes displacement and pass/fail
        prev_resp = client.post(
            reverse("tests:wizard_preview", args=[ns_report.pk, "sensitivity"]),
            data=json.dumps(
                {
                    "rows": [
                        {
                            "base_load_L": "0",
                            "extra_load_mpe": "0.025",
                            "midpoint_before_mm": "10.0",
                            "midpoint_after_mm": "12.5",
                            "min_required_mm": "2.0",
                        }
                    ]
                }
            ),
            content_type="application/json",
        )
        assert prev_resp.status_code == 200
        assert prev_resp.json()["rows"][0]["status"] == "PASS"
        assert prev_resp.json()["rows"][0]["displacement_mm"] == "2.5"

        # Sensitivity POST evaluates via evaluate_and_save_sensitivity and redirects to Step 7
        sens_post = client.post(
            reverse("tests:wizard_sensitivity", args=[ns_report.pk]),
            {
                **_mgmt("sens", 2),
                "sens-0-base_load_L": "0",
                "sens-0-extra_load_mpe": "0.025",
                "sens-0-midpoint_before_mm": "10.0",
                "sens-0-midpoint_after_mm": "12.5",
                "sens-0-min_required_mm": "2.0",
                "sens-1-base_load_L": "50",
                "sens-1-extra_load_mpe": "0.050",
                "sens-1-midpoint_before_mm": "10.0",
                "sens-1-midpoint_after_mm": "12.4",
                "sens-1-min_required_mm": "2.0",
                "action": "next",
            },
        )
        assert sens_post.status_code == 302
        assert reverse("tests:wizard_step7", args=[ns_report.pk]) in sens_post["Location"]
        ns_report.refresh_from_db()
        assert ns_report.sensitivity_test.verdict == VerdictStatus.PASS
        assert ns_report.sensitivity_test.rows.count() == 2
        assert ns_report.verdicts.get(test_code=report_models.TestVerdict.TestCode.SENSITIVITY).status == VerdictStatus.PASS

        # Single base load -> INCOMPLETE via evaluate_and_save_sensitivity
        ns_report.sensitivity_test.rows.last().delete()
        evaluate_and_save_sensitivity(ns_report, ns_report.sensitivity_test)
        ns_report.sensitivity_test.refresh_from_db()
        assert ns_report.sensitivity_test.verdict == VerdictStatus.INCOMPLETE

        # Step 7 Review renders explicit "Not implemented" notice & NA rows for extended tests
        s7_html = client.get(reverse("tests:wizard_step7", args=[ns_report.pk])).content.decode()
        assert "Not implemented" in s7_html
        for code in ("TEMPERATURE", "VOLTAGE", "CREEP", "SPAN_STABILITY"):
            tv = ns_report.verdicts.get(test_code=code)
            assert tv.status == VerdictStatus.NA
            assert "Not implemented" in tv.remarks
