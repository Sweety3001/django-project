"""Unit tests for pure-Python OIML R 76-1 parameter & Table 3 classification rules."""

from __future__ import annotations

import sys
from decimal import Decimal

import pytest

from oiml.parameters import (
    AccuracyClass,
    InstrumentParameters,
    MassUnit,
    ParameterValidationError,
    compute_min_capacity_limit,
    compute_n,
    is_valid_scale_interval_form,
    validate_class_n_limits,
    validate_d_e_relationship,
    validate_instrument_parameters,
    validate_min_capacity,
)


def test_oiml_module_has_no_django_dependency():
    """Importing oiml.parameters alone must not load Django."""
    # Check module globals directly so this holds even if pytest-django loaded django elsewhere.
    import oiml.parameters as params_mod

    assert all(not name.startswith("django") for name in vars(params_mod))
    assert "oiml.parameters" in sys.modules


class TestComputeNAndIntervalForm:
    @pytest.mark.parametrize(
        ("interval", "expected"),
        [
            (Decimal("0.001"), True),
            (Decimal("0.02"), True),
            (Decimal("0.5"), True),
            (Decimal("1"), True),
            (Decimal("20"), True),
            (Decimal("500"), True),
            (Decimal("0.3"), False),
            (Decimal("2.5"), False),
            (Decimal("4"), False),
            (Decimal("0"), False),
            (Decimal("-1"), False),
        ],
    )
    def test_scale_interval_form(self, interval: Decimal, expected: bool):
        assert is_valid_scale_interval_form(interval) is expected

    def test_compute_n_exact(self):
        assert compute_n(Decimal("150"), Decimal("0.05")) == 3000
        assert compute_n(Decimal("220"), Decimal("0.001")) == 220_000

    @pytest.mark.parametrize(
        ("max_cap", "e"),
        [
            (Decimal("0"), Decimal("0.1")),
            (Decimal("-10"), Decimal("0.1")),
            (Decimal("10"), Decimal("0")),
            (Decimal("10"), Decimal("-0.1")),
            (Decimal("10.03"), Decimal("0.05")),
        ],
    )
    def test_compute_n_invalid(self, max_cap: Decimal, e: Decimal):
        with pytest.raises(ParameterValidationError):
            compute_n(max_cap, e)


class TestDERelationship:
    def test_without_auxiliary_device_requires_e_equals_d(self):
        assert (
            validate_d_e_relationship(
                AccuracyClass.III, d=Decimal("0.05"), e=Decimal("0.05"), unit=MassUnit.KG
            )
            == []
        )
        errors = validate_d_e_relationship(
            AccuracyClass.III, d=Decimal("0.01"), e=Decimal("0.05"), unit=MassUnit.KG
        )
        assert any("must equal d" in err for err in errors)

    def test_auxiliary_device_valid_class_i_and_ii(self):
        # Class I: d = 0.0001 g (0.1 mg), e = 0.001 g (1 mg = 10^-6 kg), e == 10*d
        assert (
            validate_d_e_relationship(
                AccuracyClass.I,
                d=Decimal("0.0001"),
                e=Decimal("0.001"),
                unit=MassUnit.G,
                has_auxiliary_device=True,
            )
            == []
        )
        # Class II: d = 0.002 g, e = 0.01 g (10^-5 kg), d < e <= 10*d
        assert (
            validate_d_e_relationship(
                AccuracyClass.II,
                d=Decimal("0.002"),
                e=Decimal("0.01"),
                unit=MassUnit.G,
                has_auxiliary_device=True,
            )
            == []
        )

    def test_auxiliary_device_invalid_cases(self):
        # Forbidden on Class III
        errs_iii = validate_d_e_relationship(
            AccuracyClass.III,
            d=Decimal("0.1"),
            e=Decimal("1"),
            unit=MassUnit.G,
            has_auxiliary_device=True,
        )
        assert any("Classes I and II" in err for err in errs_iii)

        # Forbidden on multi-interval
        errs_mi = validate_d_e_relationship(
            AccuracyClass.II,
            d=Decimal("0.001"),
            e=Decimal("0.01"),
            unit=MassUnit.G,
            has_auxiliary_device=True,
            is_multi_interval=True,
        )
        assert any("multi-interval" in err for err in errs_mi)

        # e must be 10^k kg (2 g is 2*10^-3 kg, invalid)
        errs_pow = validate_d_e_relationship(
            AccuracyClass.II,
            d=Decimal("0.5"),
            e=Decimal("2"),
            unit=MassUnit.G,
            has_auxiliary_device=True,
        )
        assert any("10^k kg" in err for err in errs_pow)

        # e > 10*d invalid
        errs_ratio = validate_d_e_relationship(
            AccuracyClass.I,
            d=Decimal("0.001"),
            e=Decimal("0.1"),
            unit=MassUnit.G,
            has_auxiliary_device=True,
        )
        assert any("d < e <= 10*d" in err for err in errs_ratio)

        # Class I with d < 1 mg requires e == 1 mg
        errs_sub_mg = validate_d_e_relationship(
            AccuracyClass.I,
            d=Decimal("0.00001"),
            e=Decimal("0.01"),
            unit=MassUnit.G,
            has_auxiliary_device=True,
        )
        assert any("1 mg" in err for err in errs_sub_mg)


class TestClassNLimitsAllFourClasses:
    @pytest.mark.parametrize(
        ("acc_class", "e", "unit", "n", "d"),
        [
            # Class I: n >= 50 000, no upper bound; d < 0.1 mg exception allowed
            (AccuracyClass.I, Decimal("0.001"), MassUnit.G, 50_000, Decimal("0.001")),
            (AccuracyClass.I, Decimal("0.001"), MassUnit.G, 500_000, Decimal("0.001")),
            (AccuracyClass.I, Decimal("0.001"), MassUnit.G, 10_000, Decimal("0.00005")),
            # Class II (0.001 g <= e <= 0.05 g): 100 <= n <= 100 000
            (AccuracyClass.II, Decimal("0.001"), MassUnit.G, 100, Decimal("0.001")),
            (AccuracyClass.II, Decimal("0.05"), MassUnit.G, 100_000, Decimal("0.05")),
            # Class II (e >= 0.1 g): 5 000 <= n <= 100 000
            (AccuracyClass.II, Decimal("0.1"), MassUnit.G, 5_000, Decimal("0.1")),
            (AccuracyClass.II, Decimal("1"), MassUnit.KG, 100_000, Decimal("1")),
            # Class III (0.1 g <= e <= 2 g): 100 <= n <= 10 000
            (AccuracyClass.III, Decimal("0.1"), MassUnit.G, 100, Decimal("0.1")),
            (AccuracyClass.III, Decimal("2"), MassUnit.G, 10_000, Decimal("2")),
            # Class III (e >= 5 g): 500 <= n <= 10 000
            (AccuracyClass.III, Decimal("5"), MassUnit.G, 500, Decimal("5")),
            (AccuracyClass.III, Decimal("0.05"), MassUnit.KG, 3_000, Decimal("0.05")),
            # Class IIII (e >= 5 g): 100 <= n <= 1 000
            (AccuracyClass.IIII, Decimal("5"), MassUnit.G, 100, Decimal("5")),
            (AccuracyClass.IIII, Decimal("1"), MassUnit.KG, 1_000, Decimal("1")),
        ],
    )
    def test_valid_n_limits(
        self, acc_class: AccuracyClass, e: Decimal, unit: MassUnit, n: int, d: Decimal
    ):
        assert validate_class_n_limits(acc_class, n=n, e=e, unit=unit, d=d) == []

    @pytest.mark.parametrize(
        ("acc_class", "e", "unit", "n", "d"),
        [
            # Class I: n < 50 000 (with d >= 0.1 mg) or e < 1 mg
            (AccuracyClass.I, Decimal("0.001"), MassUnit.G, 49_999, Decimal("0.001")),
            (AccuracyClass.I, Decimal("0.0005"), MassUnit.G, 100_000, Decimal("0.0005")),
            # Class II (0.001 g <= e <= 0.05 g)
            (AccuracyClass.II, Decimal("0.01"), MassUnit.G, 99, Decimal("0.01")),
            (AccuracyClass.II, Decimal("0.05"), MassUnit.G, 100_001, Decimal("0.05")),
            # Class II (e >= 0.1 g)
            (AccuracyClass.II, Decimal("0.1"), MassUnit.G, 4_999, Decimal("0.1")),
            (AccuracyClass.II, Decimal("0.1"), MassUnit.G, 100_001, Decimal("0.1")),
            # Class III (0.1 g <= e <= 2 g)
            (AccuracyClass.III, Decimal("0.1"), MassUnit.G, 99, Decimal("0.1")),
            (AccuracyClass.III, Decimal("2"), MassUnit.G, 10_001, Decimal("2")),
            # Class III (e >= 5 g) & invalid e < 0.1 g
            (AccuracyClass.III, Decimal("5"), MassUnit.G, 499, Decimal("5")),
            (AccuracyClass.III, Decimal("5"), MassUnit.G, 10_001, Decimal("5")),
            (AccuracyClass.III, Decimal("0.05"), MassUnit.G, 1_000, Decimal("0.05")),
            # Class IIII (e >= 5 g) & invalid e < 5 g
            (AccuracyClass.IIII, Decimal("5"), MassUnit.G, 99, Decimal("5")),
            (AccuracyClass.IIII, Decimal("5"), MassUnit.G, 50, Decimal("5")),
            (AccuracyClass.IIII, Decimal("5"), MassUnit.G, 49, Decimal("5")),
            (AccuracyClass.IIII, Decimal("5"), MassUnit.G, 1_001, Decimal("5")),
            (AccuracyClass.IIII, Decimal("2"), MassUnit.G, 500, Decimal("2")),
        ],
    )
    def test_invalid_n_limits(
        self, acc_class: AccuracyClass, e: Decimal, unit: MassUnit, n: int, d: Decimal
    ):
        errors = validate_class_n_limits(acc_class, n=n, e=e, unit=unit, d=d)
        assert len(errors) >= 1


class TestMinCapacityAndFullValidation:
    @pytest.mark.parametrize(
        ("acc_class", "e", "d", "unit", "aux", "grading", "expected"),
        [
            (AccuracyClass.I, Decimal("0.001"), Decimal("0.001"), MassUnit.G, False, False, Decimal("0.1")),
            (AccuracyClass.I, Decimal("0.001"), Decimal("0.0001"), MassUnit.G, True, False, Decimal("0.01")),
            (AccuracyClass.II, Decimal("0.05"), Decimal("0.05"), MassUnit.G, False, False, Decimal("1.00")),
            (AccuracyClass.II, Decimal("0.1"), Decimal("0.1"), MassUnit.G, False, False, Decimal("5.0")),
            (AccuracyClass.III, Decimal("5"), Decimal("5"), MassUnit.G, False, False, Decimal("100")),
            (AccuracyClass.III, Decimal("5"), Decimal("5"), MassUnit.G, False, True, Decimal("25")),
            (AccuracyClass.IIII, Decimal("10"), Decimal("10"), MassUnit.G, False, False, Decimal("100")),
        ],
    )
    def test_min_capacity_limits(
        self,
        acc_class: AccuracyClass,
        e: Decimal,
        d: Decimal,
        unit: MassUnit,
        aux: bool,
        grading: bool,
        expected: Decimal,
    ):
        assert (
            compute_min_capacity_limit(
                acc_class, e=e, d=d, unit=unit, has_auxiliary_device=aux, is_grading_instrument=grading
            )
            == expected
        )

    def test_min_capacity_invalid_below_limit_and_above_max(self):
        errs_low = validate_min_capacity(
            min_capacity=Decimal("0.5"),
            max_capacity=Decimal("150"),
            accuracy_class=AccuracyClass.III,
            e=Decimal("0.05"),
            d=Decimal("0.05"),
            unit=MassUnit.KG,
        )
        assert any("below" in err for err in errs_low)

        errs_high = validate_min_capacity(
            min_capacity=Decimal("150"),
            max_capacity=Decimal("150"),
            accuracy_class=AccuracyClass.III,
            e=Decimal("0.05"),
            d=Decimal("0.05"),
            unit=MassUnit.KG,
        )
        assert any("less than max_capacity" in err for err in errs_high)

    @pytest.mark.parametrize(
        "params",
        [
            InstrumentParameters(
                accuracy_class=AccuracyClass.I,
                max_capacity=Decimal("220"),
                min_capacity=Decimal("0.01"),
                d=Decimal("0.0001"),
                e=Decimal("0.001"),
                unit=MassUnit.G,
                has_auxiliary_device=True,
            ),
            InstrumentParameters(
                accuracy_class=AccuracyClass.II,
                max_capacity=Decimal("3200"),
                min_capacity=Decimal("5"),
                d=Decimal("0.1"),
                e=Decimal("0.1"),
                unit=MassUnit.G,
            ),
            InstrumentParameters(
                accuracy_class=AccuracyClass.III,
                max_capacity=Decimal("150"),
                min_capacity=Decimal("1"),
                d=Decimal("0.05"),
                e=Decimal("0.05"),
                unit=MassUnit.KG,
            ),
            InstrumentParameters(
                accuracy_class=AccuracyClass.IIII,
                max_capacity=Decimal("500"),
                min_capacity=Decimal("5"),
                d=Decimal("0.5"),
                e=Decimal("0.5"),
                unit=MassUnit.KG,
            ),
        ],
    )
    def test_validate_instrument_parameters_valid_all_classes(self, params: InstrumentParameters):
        result = validate_instrument_parameters(params)
        assert result.is_valid is True
        assert result.errors == ()
        assert result.n is not None

    def test_validate_instrument_parameters_collects_multiple_errors(self):
        bad = InstrumentParameters(
            accuracy_class=AccuracyClass.IIII,
            max_capacity=Decimal("1000"),
            min_capacity=Decimal("1"),
            d=Decimal("0.2"),
            e=Decimal("0.5"),
            unit=MassUnit.KG,
            has_auxiliary_device=False,
        )
        result = validate_instrument_parameters(bad)
        assert result.is_valid is False
        assert result.n == 2000
        assert len(result.errors) == 3  # e != d, n > 1000, Min < 10*e (5 kg)
