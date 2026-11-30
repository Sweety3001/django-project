"""Unit tests for OIML R 76-1 Table 6 MPE calculations at every band boundary."""

from __future__ import annotations

from decimal import Decimal

import pytest

from oiml.mpe import MPEValidationError, VerificationStage, mpe
from oiml.parameters import AccuracyClass


class TestMPEAllClassBoundaries:
    """Test every band boundary (0, b1, >b1, b2, >b2, b3, >b3) for all 4 classes."""

    @pytest.mark.parametrize(
        ("acc_class", "e", "b1", "b2", "b3"),
        [
            (AccuracyClass.I, Decimal("0.001"), Decimal("50000"), Decimal("200000"), None),
            (AccuracyClass.II, Decimal("0.05"), Decimal("5000"), Decimal("20000"), Decimal("100000")),
            (AccuracyClass.III, Decimal("0.5"), Decimal("500"), Decimal("2000"), Decimal("10000")),
            (AccuracyClass.IIII, Decimal("2"), Decimal("50"), Decimal("200"), Decimal("1000")),
        ],
    )
    @pytest.mark.parametrize(
        ("stage", "stage_mult"),
        [
            ("verification", Decimal("1")),
            ("in_service", Decimal("2")),
            (VerificationStage.VERIFICATION, Decimal("1")),
            (VerificationStage.IN_SERVICE, Decimal("2")),
        ],
    )
    def test_band_boundaries_for_class_and_stage(
        self,
        acc_class: AccuracyClass,
        e: Decimal,
        b1: Decimal,
        b2: Decimal,
        b3: Decimal | None,
        stage: VerificationStage | str,
        stage_mult: Decimal,
    ):
        eps = Decimal("0.0001") * e

        # Band 1: 0 <= m <= b1 -> +/- 0.5*e (verification) or +/- 1.0*e (in_service)
        expected_b1 = Decimal("0.5") * e * stage_mult
        assert mpe(Decimal("0"), e, acc_class, stage) == expected_b1
        assert mpe(b1 * e - eps, e, acc_class, stage) == expected_b1
        assert mpe(b1 * e, e, acc_class, stage) == expected_b1

        # Band 2: b1 < m <= b2 -> +/- 1.0*e (verification) or +/- 2.0*e (in_service)
        expected_b2 = Decimal("1.0") * e * stage_mult
        assert mpe(b1 * e + eps, e, acc_class, stage) == expected_b2
        assert mpe((b1 + Decimal("1")) * e, e, acc_class, stage) == expected_b2
        assert mpe(b2 * e - eps, e, acc_class, stage) == expected_b2
        assert mpe(b2 * e, e, acc_class, stage) == expected_b2

        # Band 3: m > b2 (up to b3 if defined) -> +/- 1.5*e (verification) or +/- 3.0*e (in_service)
        expected_b3 = Decimal("1.5") * e * stage_mult
        assert mpe(b2 * e + eps, e, acc_class, stage) == expected_b3
        assert mpe((b2 + Decimal("1")) * e, e, acc_class, stage) == expected_b3

        if b3 is None:
            # Class I has no upper bound in Table 6
            assert mpe(Decimal("500000") * e, e, acc_class, stage) == expected_b3
        else:
            assert mpe(b3 * e - eps, e, acc_class, stage) == expected_b3
            assert mpe(b3 * e, e, acc_class, stage) == expected_b3
            # Just above b3 exceeds Table 6 upper limit
            with pytest.raises(MPEValidationError, match="exceeds"):
                mpe(b3 * e + eps, e, acc_class, stage)

    def test_accepts_string_class_and_default_stage(self):
        assert mpe(Decimal("25"), Decimal("0.05"), "III") == Decimal("0.025")
        assert mpe(Decimal("100"), Decimal("0.05"), "III") == Decimal("0.050")
        assert mpe(Decimal("100"), Decimal("0.05"), "III", "in_service") == Decimal("0.100")

    def test_rejects_invalid_inputs(self):
        with pytest.raises(MPEValidationError, match="non-negative"):
            mpe(Decimal("-0.01"), Decimal("0.1"), AccuracyClass.III)

        with pytest.raises(MPEValidationError, match="> 0"):
            mpe(Decimal("10"), Decimal("0"), AccuracyClass.III)

        with pytest.raises(MPEValidationError, match="not float"):
            mpe(10.0, Decimal("0.1"), AccuracyClass.III)  # type: ignore[arg-type]

        with pytest.raises(MPEValidationError, match="Invalid accuracy_class"):
            mpe(Decimal("10"), Decimal("0.1"), "V")

        with pytest.raises(MPEValidationError, match="Invalid stage"):
            mpe(Decimal("10"), Decimal("0.1"), "III", "initial")
