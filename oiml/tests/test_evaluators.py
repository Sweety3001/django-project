"""Pytest suite for OIML R 76-1 / R 76-2 pure-Python test evaluators."""

from __future__ import annotations

from decimal import Decimal

import pytest

from oiml.evaluators import (
    Direction,
    DiscriminationCheckInput,
    EccentricityPositionInput,
    EvaluationError,
    IndicationType,
    RepeatabilityProtocol,
    RepeatabilityReadingInput,
    SensitivityCheckInput,
    TareSettingInput,
    Verdict,
    WeighingPointInput,
    ZeroSettingInput,
    evaluate_discrimination,
    evaluate_eccentricity,
    evaluate_repeatability,
    evaluate_sensitivity,
    evaluate_weighing_performance,
    evaluate_zero_setting_and_tare,
)
from oiml.parameters import AccuracyClass


class TestWeighingPerformanceEvaluator:
    def _ten_step_points(self, fail_last: bool = False) -> list[WeighingPointInput]:
        # Class III, Max = 150 kg, e = d = 0.05 kg (MPE: 0.025 <= 25 kg; 0.050 <= 100 kg; 0.075 > 100 kg)
        loads = [
            Decimal("1"), Decimal("10"), Decimal("25"), Decimal("30"), Decimal("50"),
            Decimal("75"), Decimal("100"), Decimal("110"), Decimal("130"), Decimal("150"),
        ]
        points: list[WeighingPointInput] = []
        for l_val in loads:
            points.append(
                WeighingPointInput(load_L=l_val, indication_I=l_val, direction=Direction.ASC)
            )
        for idx, l_val in enumerate(reversed(loads)):
            ind = l_val + Decimal("0.10") if (fail_last and idx == 0) else l_val
            points.append(
                WeighingPointInput(load_L=l_val, indication_I=ind, direction=Direction.DESC)
            )
        return points

    def test_weighing_without_tare_pass_and_fail(self):
        res_pass = evaluate_weighing_performance(
            self._ten_step_points(fail_last=False),
            e=Decimal("0.05"),
            d=Decimal("0.05"),
            accuracy_class=AccuracyClass.III,
        )
        assert res_pass.verdict == Verdict.PASS
        assert res_pass.distinct_load_steps == 10
        assert res_pass.has_tare is False
        assert res_pass.mpe_used == Decimal("0.075")

        res_fail = evaluate_weighing_performance(
            self._ten_step_points(fail_last=True),
            e=Decimal("0.05"),
            d=Decimal("0.05"),
            accuracy_class=AccuracyClass.III,
        )
        assert res_fail.verdict == Verdict.FAIL
        assert res_fail.max_abs_error == Decimal("0.10")

    def test_weighing_with_tare_evaluates_mpe_on_net_load(self):
        # Tare = 40 kg; Net loads 1..100 kg (5 steps); at Net = 20 kg MPE = 0.025 kg (not gross 60 kg MPE 0.050!)
        net_loads = [Decimal("1"), Decimal("20"), Decimal("50"), Decimal("80"), Decimal("100")]
        points = [
            WeighingPointInput(load_L=nl, indication_I=nl, direction=Direction.ASC, tare_T=Decimal("40"))
            for nl in net_loads
        ] + [
            WeighingPointInput(
                load_L=nl,
                indication_I=(nl + Decimal("0.030") if nl == Decimal("20") else nl),
                direction=Direction.DESC,
                tare_T=Decimal("40"),
            )
            for nl in reversed(net_loads)
        ]
        res = evaluate_weighing_performance(
            points,
            e=Decimal("0.05"),
            d=Decimal("0.05"),
            accuracy_class=AccuracyClass.III,
        )
        assert res.has_tare is True
        assert res.distinct_load_steps == 5
        # Net 20 kg error 0.030 > net MPE 0.025 -> FAIL
        assert res.verdict == Verdict.FAIL

    def test_weighing_requires_min_steps_and_both_directions(self):
        few_points = [
            WeighingPointInput(load_L=Decimal("10"), indication_I=Decimal("10"), direction="ASC"),
            WeighingPointInput(load_L=Decimal("10"), indication_I=Decimal("10"), direction="DESC"),
        ]
        with pytest.raises(EvaluationError, match="at least 10"):
            evaluate_weighing_performance(few_points, e="0.05", d="0.05", accuracy_class="III")

        asc_only = [
            WeighingPointInput(load_L=Decimal(str(i * 10)), indication_I=Decimal(str(i * 10)), direction="ASC")
            for i in range(1, 11)
        ]
        with pytest.raises(EvaluationError, match="both ASC.*DESC"):
            evaluate_weighing_performance(asc_only, e="0.05", d="0.05", accuracy_class="III")

    def test_weighing_min_max_coverage_rules(self):
        # Loads 5-50 kg on a 1-150 kg instrument omit both Min (1 kg) and Max (150 kg)
        partial_loads = [Decimal("5"), Decimal("10"), Decimal("20"), Decimal("35"), Decimal("50")]
        partial_pts = [
            WeighingPointInput(load_L=lv, indication_I=lv, direction=Direction.ASC)
            for lv in partial_loads
        ] + [
            WeighingPointInput(load_L=lv, indication_I=lv, direction=Direction.DESC)
            for lv in reversed(partial_loads)
        ]
        with pytest.raises(EvaluationError, match="Max.*ASC and DESC"):
            evaluate_weighing_performance(
                partial_pts,
                e="0.05",
                d="0.05",
                accuracy_class="III",
                min_load_steps=5,
                max_capacity="150",
                min_capacity="1",
                unit="kg",
            )

        # Class I balance with Min = 0.01 g (10 mg < 100 mg) does NOT require Min
        sub_100mg_loads = [
            Decimal("0.1"), Decimal("25"), Decimal("50"), Decimal("75"), Decimal("100"),
            Decimal("125"), Decimal("150"), Decimal("175"), Decimal("200"), Decimal("220"),
        ]
        sub_100mg_pts = [
            WeighingPointInput(load_L=lv, indication_I=lv, direction=Direction.ASC)
            for lv in sub_100mg_loads
        ] + [
            WeighingPointInput(load_L=lv, indication_I=lv, direction=Direction.DESC)
            for lv in reversed(sub_100mg_loads)
        ]
        res = evaluate_weighing_performance(
            sub_100mg_pts,
            e="0.001",
            d="0.0001",
            accuracy_class="I",
            min_load_steps=10,
            max_capacity="220",
            min_capacity="0.01",
            unit="g",
        )
        assert res.verdict == Verdict.PASS


class TestEccentricityEvaluator:
    def test_eccentricity_four_quadrants_pass_and_fail(self):
        # Max = 150 kg, 1/3 Max = 50 kg (m = 1000 -> MPE = 0.050 kg)
        positions = [
            EccentricityPositionInput("CENTER", Decimal("50"), Decimal("50.00")),
            EccentricityPositionInput("POS_1", Decimal("50"), Decimal("50.02"), delta_L=Decimal("0.010")),
            EccentricityPositionInput("POS_2", Decimal("50"), Decimal("50.00")),
            EccentricityPositionInput("POS_3", Decimal("50"), Decimal("49.95")),
            EccentricityPositionInput("POS_4", Decimal("50"), Decimal("50.05")),
        ]
        res = evaluate_eccentricity(
            positions,
            max_capacity=Decimal("150"),
            e=Decimal("0.05"),
            d=Decimal("0.05"),
            accuracy_class=AccuracyClass.III,
            support_points=4,
        )
        assert res.recommended_load == Decimal("50")
        assert res.required_positions == 4
        assert res.mpe_used == Decimal("0.050")
        assert res.verdict == Verdict.PASS

        # Push POS_2 outside MPE -> FAIL
        positions_fail = list(positions)
        positions_fail[2] = EccentricityPositionInput("POS_2", Decimal("50"), Decimal("50.10"))
        res_fail = evaluate_eccentricity(
            positions_fail, max_capacity="150", e="0.05", d="0.05", accuracy_class="III", support_points=4
        )
        assert res_fail.verdict == Verdict.FAIL
        assert res_fail.max_abs_error == Decimal("0.10")

    def test_eccentricity_more_than_four_supports_requires_n_positions(self):
        positions = [
            EccentricityPositionInput(f"POS_{i}", Decimal("1000"), Decimal("1000"))
            for i in range(1, 6)
        ]
        with pytest.raises(EvaluationError, match="at least 6"):
            evaluate_eccentricity(
                positions, max_capacity="3000", e="1", d="1", accuracy_class="III", support_points=6
            )


class TestRepeatabilityEvaluator:
    def test_repeatability_class_iii_verification_3_repeats_pass_and_fail(self):
        # Class III, Max = 150 kg, e = 0.05 kg, L = 120 kg (m = 2400 -> MPE = 0.075 kg)
        readings_pass = [
            RepeatabilityReadingInput("120", "120.00", delta_L="0.020"),  # P = 120.005
            RepeatabilityReadingInput("120", "120.05", delta_L="0.025"),  # P = 120.050
            RepeatabilityReadingInput("120", "120.05", delta_L="0.015"),  # P = 120.060 -> spread = 0.055 <= 0.075
        ]
        res_pass = evaluate_repeatability(
            readings_pass,
            max_capacity="150",
            e="0.05",
            d="0.05",
            accuracy_class="III",
            protocol=RepeatabilityProtocol.VERIFICATION,
        )
        assert res_pass.required_repeats == 3
        assert res_pass.spread == Decimal("0.055")
        assert res_pass.mpe_used == Decimal("0.075")
        assert res_pass.verdict == Verdict.PASS

        # Wide spread: min P = 119.95, max P = 120.05 -> spread = 0.10 > 0.075 -> FAIL
        readings_fail = [
            RepeatabilityReadingInput("120", "119.95"),
            RepeatabilityReadingInput("120", "120.00"),
            RepeatabilityReadingInput("120", "120.05"),
        ]
        res_fail = evaluate_repeatability(
            readings_fail, max_capacity="150", e="0.05", d="0.05", accuracy_class="III"
        )
        assert res_fail.spread == Decimal("0.10")
        assert res_fail.verdict == Verdict.FAIL

    def test_repeatability_enforces_class_and_protocol_counts(self):
        three_readings = [RepeatabilityReadingInput("100", "100") for _ in range(3)]
        # Class II verification requires 6 repeats
        with pytest.raises(EvaluationError, match="at least 6"):
            evaluate_repeatability(
                three_readings, max_capacity="200", e="0.01", d="0.01", accuracy_class="II"
            )
        # Type evaluation requires 10 repeats for any class
        with pytest.raises(EvaluationError, match="at least 10"):
            evaluate_repeatability(
                three_readings,
                max_capacity="150",
                e="0.05",
                d="0.05",
                accuracy_class="III",
                protocol=RepeatabilityProtocol.TYPE_EVAL,
            )


class TestDiscriminationEvaluator:
    def test_digital_discrimination_1_4_d_step(self):
        checks = [
            DiscriminationCheckInput(
                base_load_L=Decimal("1"),
                extra_load_added=Decimal("0.07"),  # 1.4 * 0.05
                indication_before_I=Decimal("1.00"),
                indication_after_I=Decimal("1.05"),
            ),
            DiscriminationCheckInput(
                base_load_L=Decimal("75"),
                extra_load_added=Decimal("0.07"),
                indication_before_I=Decimal("75.00"),
                indication_after_I=Decimal("75.05"),
            ),
            DiscriminationCheckInput(
                base_load_L=Decimal("150"),
                extra_load_added=Decimal("0.07"),
                indication_before_I=Decimal("150.00"),
                indication_after_I=Decimal("150.05"),
            ),
        ]
        res_pass = evaluate_discrimination(
            checks, indication_type=IndicationType.DIGITAL, e="0.05", d="0.05", accuracy_class="III"
        )
        assert res_pass.verdict == Verdict.PASS

        # Stuck display on last load -> FAIL
        checks_fail = list(checks)
        checks_fail[2] = DiscriminationCheckInput(
            base_load_L=Decimal("150"),
            extra_load_added=Decimal("0.07"),
            indication_before_I=Decimal("150.00"),
            indication_after_I=Decimal("150.00"),
        )
        res_fail = evaluate_discrimination(
            checks_fail, indication_type="digital", e="0.05", d="0.05", accuracy_class="III"
        )
        assert res_fail.verdict == Verdict.FAIL

    def test_analogue_and_non_self_indicating_discrimination(self):
        analogue_checks = [
            DiscriminationCheckInput(
                base_load_L=Decimal("10"),
                extra_load_added=Decimal("0.025"),
                displacement_mm=Decimal("1.5"),
                full_mpe_displacement_mm=Decimal("2.0"),  # 1.5 >= 0.7 * 2.0 = 1.4 -> PASS
            )
            for _ in range(3)
        ]
        assert (
            evaluate_discrimination(
                analogue_checks, indication_type="analogue", e="0.05", d="0.05", accuracy_class="III"
            ).verdict
            == Verdict.PASS
        )

        non_self_checks = [
            DiscriminationCheckInput(
                base_load_L=Decimal("10"),
                extra_load_added=Decimal("0.010"),  # 0.4 * 0.025
                displacement_mm=Decimal("1.0"),
            )
            for _ in range(3)
        ]
        assert (
            evaluate_discrimination(
                non_self_checks,
                indication_type="non_self_indicating",
                e="0.05",
                d="0.05",
                accuracy_class="III",
            ).verdict
            == Verdict.PASS
        )


class TestZeroSettingAndTareEvaluator:
    def test_zero_and_tare_accuracy_plus_net_weighing(self):
        # e = d = 0.05 kg -> 0.25*e = 0.0125 kg
        zero_pass = [ZeroSettingInput(preload_L="0", indication_I="0.00", delta_L="0.020")]  # E0 = 0.005 <= 0.0125
        tare_setting = [TareSettingInput(tare_load_T="20", indication_I="0.00", delta_L="0.020")]  # ET = 0.005 <= 0.0125
        net_loads = [Decimal("1"), Decimal("10"), Decimal("25"), Decimal("50"), Decimal("80")]
        tare_points = [
            WeighingPointInput(load_L=nl, indication_I=nl, direction="ASC", tare_T="20")
            for nl in net_loads
        ] + [
            WeighingPointInput(load_L=nl, indication_I=nl, direction="DESC", tare_T="20")
            for nl in reversed(net_loads)
        ]

        res = evaluate_zero_setting_and_tare(
            zero_checks=zero_pass,
            e="0.05",
            d="0.05",
            accuracy_class="III",
            tare_setting_checks=tare_setting,
            tare_weighing_points=tare_points,
        )
        assert res.accuracy_limit == Decimal("0.0125")
        assert res.max_zero_error == Decimal("0.005")
        assert res.max_tare_setting_error == Decimal("0.005")
        assert res.tare_weighing_result is not None
        assert res.verdict == Verdict.PASS

        # Zero error exceeding 0.25*e -> FAIL (E0 = 0 + 0.025 - 0.005 = 0.020 > 0.0125)
        zero_fail = [ZeroSettingInput(preload_L="0", indication_I="0.00", delta_L="0.005")]
        res_fail = evaluate_zero_setting_and_tare(
            zero_checks=zero_fail, e="0.05", d="0.05", accuracy_class="III"
        )
        assert res_fail.verdict == Verdict.FAIL

    def test_zero_and_tare_limits_respect_clause_452_and_463(self):
        # Auxiliary device (e=0.01 g, d=0.001 g) does NOT alter Clause 4.5.2 or Clause 4.6.3 limits:
        # zero_limit = 0.25*e = 0.0025 g; tare_limit = 0.25*e = 0.0025 g
        res_aux = evaluate_zero_setting_and_tare(
            zero_checks=[ZeroSettingInput(preload_L="0", indication_I="0.002", delta_L=None)],
            e="0.01",
            d="0.001",
            accuracy_class="II",
            has_auxiliary_device=True,
            is_mechanical_digital=False,
            tare_setting_checks=[TareSettingInput(tare_load_T="10", indication_I="0.002", delta_L=None)],
        )
        assert res_aux.accuracy_limit == Decimal("0.0025")
        assert res_aux.tare_limit == Decimal("0.0025")
        assert res_aux.zero_verdict == Verdict.PASS
        assert res_aux.tare_verdict == Verdict.PASS

        # Mechanical instrument with digital indication (Clause 4.6.3):
        # zero_limit stays 0.25*e (0.0125), tare_limit is 0.5*d (0.025 when e=d=0.05)
        res_mech = evaluate_zero_setting_and_tare(
            zero_checks=[ZeroSettingInput(preload_L="0", indication_I="0.020", delta_L=None)],
            e="0.05",
            d="0.05",
            accuracy_class="III",
            is_mechanical_digital=True,
            tare_setting_checks=[TareSettingInput(tare_load_T="20", indication_I="0.020", delta_L=None)],
        )
        assert res_mech.accuracy_limit == Decimal("0.0125")
        assert res_mech.tare_limit == Decimal("0.025")
        assert res_mech.zero_verdict == Verdict.FAIL
        assert res_mech.tare_verdict == Verdict.PASS
        assert res_mech.verdict == Verdict.FAIL


class TestSensitivityEvaluator:
    def test_sensitivity_pass_fail_and_min_two_loads(self):
        # Class III beam balance, e = 5 g, loads 0 g (MPE = 2.5 g) and 10000 g (MPE = 5.0 g)
        checks = [
            SensitivityCheckInput(
                base_load_L=Decimal("0"),
                extra_load_added=Decimal("2.5"),
                midpoint_before_mm=Decimal("10.0"),
                midpoint_after_mm=Decimal("12.5"),
                min_required_displacement_mm=Decimal("2.0"),
            ),
            SensitivityCheckInput(
                base_load_L=Decimal("10000"),
                extra_load_added=Decimal("5.0"),
                midpoint_before_mm=Decimal("10.0"),
                midpoint_after_mm=Decimal("12.2"),
                min_required_displacement_mm=Decimal("2.0"),
            ),
        ]
        res_pass = evaluate_sensitivity(checks, e="5", accuracy_class="III")
        assert res_pass.verdict == Verdict.PASS
        assert res_pass.mpe_used == Decimal("5.0")

        # Insufficient displacement -> FAIL
        checks_fail = [checks[0], SensitivityCheckInput("10000", "5.0", "10.0", "11.2", "2.0")]
        assert evaluate_sensitivity(checks_fail, e="5", accuracy_class="III").verdict == Verdict.FAIL

        with pytest.raises(EvaluationError, match="at least 2 different base loads"):
            evaluate_sensitivity([checks[0]], e="5", accuracy_class="III")
