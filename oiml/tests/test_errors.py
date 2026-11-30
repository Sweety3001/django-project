"""Unit tests with worked examples for OIML R 76-1 weighing error computations."""

from __future__ import annotations

from decimal import Decimal

import pytest

from oiml.errors import (
    ErrorCalculationError,
    compute_pre_rounding_indication,
    compute_weighing_error,
)
from oiml.parameters import AccuracyClass


class TestWorkedWeighingExamples:
    def test_worked_example_1_direct_reading_pass_and_fail(self):
        """Worked example: Class III scale, e = d = 0.05 kg, verification stage.

        - Load L = 20.00 kg (m = 400 <= 500 -> MPE = 0.5*e = 0.025 kg)
        - Indication I = 20.00 kg -> E = 0.00 kg -> PASS
        - Load L = 50.00 kg (m = 1000 -> MPE = 1.0*e = 0.050 kg)
        - Indication I = 50.05 kg -> E = +0.05 kg (exact MPE boundary) -> PASS
        - Indication I = 50.10 kg -> E = +0.10 kg > 0.050 kg -> FAIL
        """
        res_pass_zero = compute_weighing_error(
            load=Decimal("20.00"),
            indication=Decimal("20.00"),
            e=Decimal("0.05"),
            d=Decimal("0.05"),
            accuracy_class=AccuracyClass.III,
            stage="verification",
        )
        assert res_pass_zero.raw_error_E == Decimal("0.00")
        assert res_pass_zero.corrected_error_Ec == Decimal("0.00")
        assert res_pass_zero.used_changeover is False
        assert res_pass_zero.mpe_limit == Decimal("0.025")
        assert res_pass_zero.is_pass is True

        res_boundary_pass = compute_weighing_error(
            load=Decimal("50.00"),
            indication=Decimal("50.05"),
            e=Decimal("0.05"),
            d=Decimal("0.05"),
            accuracy_class=AccuracyClass.III,
            stage="verification",
        )
        assert res_boundary_pass.raw_error_E == Decimal("0.05")
        assert res_boundary_pass.mpe_limit == Decimal("0.050")
        assert res_boundary_pass.is_pass is True

        res_fail = compute_weighing_error(
            load=Decimal("50.00"),
            indication=Decimal("50.10"),
            e=Decimal("0.05"),
            d=Decimal("0.05"),
            accuracy_class=AccuracyClass.III,
            stage="verification",
        )
        assert res_fail.raw_error_E == Decimal("0.10")
        assert res_fail.is_pass is False

    def test_worked_example_2_changeover_reveals_hidden_failure(self):
        """Worked example: changeover method when d < e exposes a failure masked by rounding.

        Class III, e = 0.05 kg, d = 0.02 kg, L = 20.00 kg (m = 400 -> MPE = 0.025 kg):
        - Indication I = 20.02 kg -> raw E = +0.02 kg (appears <= 0.025 kg!)
        - Changeover weights added: delta_L = 0.002 kg
        - P = 20.02 + 0.5*(0.02) - 0.002 = 20.028 kg
        - E_c = E + 0.5*d - delta_L = 0.02 + 0.010 - 0.002 = +0.028 kg
        - |E_c| = 0.028 > 0.025 -> FAIL
        """
        res = compute_weighing_error(
            load=Decimal("20.00"),
            indication=Decimal("20.02"),
            e=Decimal("0.05"),
            d=Decimal("0.02"),
            accuracy_class=AccuracyClass.III,
            stage="verification",
            delta_L=Decimal("0.002"),
        )
        assert res.used_changeover is True
        assert res.raw_error_E == Decimal("0.02")
        assert res.pre_rounding_P == Decimal("20.028")
        assert res.corrected_error_Ec == Decimal("0.028")
        assert res.mpe_limit == Decimal("0.025")
        assert res.is_pass is False

    def test_worked_example_3_changeover_negative_error_passes(self):
        """Worked example: Class II balance, e = 0.1 g, d = 0.02 g, L = 500 g.

        - m = 500 / 0.1 = 5000 (Band 1 boundary -> MPE = 0.5*e = 0.05 g)
        - I = 499.96 g -> raw E = -0.04 g
        - delta_L = 0.014 g
        - E_c = -0.04 + 0.5*(0.02) - 0.014 = -0.04 + 0.010 - 0.014 = -0.044 g
        - |-0.044| <= 0.05 -> PASS
        """
        res = compute_weighing_error(
            load=Decimal("500.00"),
            indication=Decimal("499.96"),
            e=Decimal("0.1"),
            d=Decimal("0.02"),
            accuracy_class=AccuracyClass.II,
            stage="verification",
            delta_L=Decimal("0.014"),
        )
        assert res.raw_error_E == Decimal("-0.04")
        assert res.corrected_error_Ec == Decimal("-0.044")
        assert res.mpe_limit == Decimal("0.05")
        assert res.is_pass is True

    def test_worked_example_4_in_service_and_zero_correction(self):
        """Worked example: in-service (2x MPE) with initial zero error E0 correction.

        Class III, e = d = 0.05 kg, L = 120.00 kg (m = 2400 -> Band 3 -> 1.5*e = 0.075 kg;
        in-service MPE = 2 * 0.075 = 0.150 kg):
        - Zero error E0 = -0.020 kg
        - I = 120.10 kg, delta_L = 0.015 kg
        - E_c = 0.10 + 0.025 - 0.015 = +0.110 kg
        - net_error = E_c - E0 = 0.110 - (-0.020) = +0.130 kg <= 0.150 kg -> PASS
        """
        res = compute_weighing_error(
            load=Decimal("120.00"),
            indication=Decimal("120.10"),
            e=Decimal("0.05"),
            d=Decimal("0.05"),
            accuracy_class=AccuracyClass.III,
            stage="in_service",
            delta_L=Decimal("0.015"),
            zero_error_E0=Decimal("-0.020"),
        )
        assert res.corrected_error_Ec == Decimal("0.110")
        assert res.net_error == Decimal("0.130")
        assert res.mpe_limit == Decimal("0.150")
        assert res.is_pass is True


class TestPreRoundingAndValidation:
    def test_compute_pre_rounding_indication(self):
        p = compute_pre_rounding_indication(
            indication=Decimal("100.00"),
            d=Decimal("0.05"),
            delta_L=Decimal("0.020"),
        )
        assert p == Decimal("100.005")

    def test_invalid_inputs_raise_error(self):
        with pytest.raises(ErrorCalculationError, match="delta_L is required"):
            compute_weighing_error(
                load=Decimal("10"),
                indication=Decimal("10"),
                e=Decimal("0.1"),
                d=Decimal("0.05"),
                accuracy_class="III",
                use_changeover=True,
            )

        with pytest.raises(ErrorCalculationError, match="cannot exceed e"):
            compute_weighing_error(
                load=Decimal("10"),
                indication=Decimal("10"),
                e=Decimal("0.05"),
                d=Decimal("0.1"),
                accuracy_class="III",
            )

        with pytest.raises(ErrorCalculationError, match=">= 0"):
            compute_weighing_error(
                load=Decimal("10"),
                indication=Decimal("10"),
                e=Decimal("0.1"),
                d=Decimal("0.05"),
                accuracy_class="III",
                delta_L=Decimal("-0.01"),
            )
