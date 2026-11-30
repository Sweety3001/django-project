"""Pure-Python OIML R 76-1 Maximum Permissible Error (MPE) calculations.

Implements OIML R 76-1 (2006) Table 6 (initial / type evaluation MPE) and
Clause 3.5.2 (in-service MPE = 2 * verification MPE) using exact ``Decimal``
comparisons without floating-point rounding drift.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from oiml.parameters import AccuracyClass, ParameterValidationError, to_decimal


class VerificationStage(str, Enum):
    """Inspection stage determining the MPE multiplier."""

    VERIFICATION = "verification"
    IN_SERVICE = "in_service"


class MPEValidationError(ParameterValidationError):
    """Raised when MPE arguments are invalid or exceed Table 6 bounds."""


@dataclass(frozen=True)
class MPEBand:
    """Single load band from OIML R 76-1 Table 6 expressed in multiples of ``e``."""

    low_e: Decimal
    high_e: Decimal | None
    factor_e: Decimal
    include_low: bool = False


# OIML R 76-1 (2006), Table 6 — Maximum permissible errors on initial verification
_TABLE_6_BANDS: dict[AccuracyClass, tuple[MPEBand, ...]] = {
    AccuracyClass.I: (
        MPEBand(Decimal("0"), Decimal("50000"), Decimal("0.5"), include_low=True),
        MPEBand(Decimal("50000"), Decimal("200000"), Decimal("1.0")),
        MPEBand(Decimal("200000"), None, Decimal("1.5")),
    ),
    AccuracyClass.II: (
        MPEBand(Decimal("0"), Decimal("5000"), Decimal("0.5"), include_low=True),
        MPEBand(Decimal("5000"), Decimal("20000"), Decimal("1.0")),
        MPEBand(Decimal("20000"), Decimal("100000"), Decimal("1.5")),
    ),
    AccuracyClass.III: (
        MPEBand(Decimal("0"), Decimal("500"), Decimal("0.5"), include_low=True),
        MPEBand(Decimal("500"), Decimal("2000"), Decimal("1.0")),
        MPEBand(Decimal("2000"), Decimal("10000"), Decimal("1.5")),
    ),
    AccuracyClass.IIII: (
        MPEBand(Decimal("0"), Decimal("50"), Decimal("0.5"), include_low=True),
        MPEBand(Decimal("50"), Decimal("200"), Decimal("1.0")),
        MPEBand(Decimal("200"), Decimal("1000"), Decimal("1.5")),
    ),
}

_STAGE_MULTIPLIER: dict[VerificationStage, Decimal] = {
    VerificationStage.VERIFICATION: Decimal("1"),
    VerificationStage.IN_SERVICE: Decimal("2"),
}


def _parse_accuracy_class(value: AccuracyClass | str) -> AccuracyClass:
    if isinstance(value, AccuracyClass):
        return value
    try:
        return AccuracyClass(value)
    except ValueError as exc:
        raise MPEValidationError(f"Invalid accuracy_class: {value!r}") from exc


def _parse_stage(value: VerificationStage | str) -> VerificationStage:
    if isinstance(value, VerificationStage):
        return value
    try:
        return VerificationStage(value)
    except ValueError as exc:
        raise MPEValidationError(
            f"Invalid stage {value!r}; expected 'verification' or 'in_service'."
        ) from exc


def mpe(
    load: Decimal | int | str,
    e: Decimal | int | str,
    accuracy_class: AccuracyClass | str,
    stage: VerificationStage | str = VerificationStage.VERIFICATION,
) -> Decimal:
    """Compute the OIML R 76-1 Maximum Permissible Error magnitude for ``load``.

    Args:
        load: Applied test load (or net load when tare is active), >= 0, in the
            same mass unit as ``e``.
        e: Verification scale interval (> 0).
        accuracy_class: Accuracy class (``AccuracyClass`` or ``"I"``..``"IIII"``).
        stage: ``"verification"`` (initial/type evaluation, Table 6) or
            ``"in_service"`` (2x verification MPE per Clause 3.5.2).

    Returns:
        Positive ``Decimal`` MPE magnitude in the same mass unit as ``load`` and ``e``.

    Raises:
        MPEValidationError: If ``load < 0``, ``e <= 0``, ``accuracy_class`` or
            ``stage`` is invalid, or ``load / e`` exceeds Table 6's upper limit
            for Classes II, III, or IIII.
    """
    try:
        load_dec = to_decimal(load, "load")
        e_dec = to_decimal(e, "e")
    except ParameterValidationError as exc:
        raise MPEValidationError(str(exc)) from exc
    acc_class = _parse_accuracy_class(accuracy_class)
    parsed_stage = _parse_stage(stage)

    if load_dec < 0:
        raise MPEValidationError(f"load must be non-negative (got {load_dec}).")
    if e_dec <= 0:
        raise MPEValidationError(f"Verification scale interval e must be > 0 (got {e_dec}).")

    # Compare load against band_bound * e directly to avoid division rounding.
    for band in _TABLE_6_BANDS[acc_class]:
        low_limit = band.low_e * e_dec
        in_low = load_dec >= low_limit if band.include_low else load_dec > low_limit
        in_high = True if band.high_e is None else load_dec <= (band.high_e * e_dec)
        if in_low and in_high:
            return band.factor_e * e_dec * _STAGE_MULTIPLIER[parsed_stage]

    max_band_e = _TABLE_6_BANDS[acc_class][-1].high_e
    raise MPEValidationError(
        f"Load {load_dec} exceeds Class {acc_class.value} Table 6 upper limit of {max_band_e}*e ({max_band_e * e_dec})."
    )
