"""Pure-Python OIML R 76-1 weighing error & changeover-point calculations.

Implements raw error (``E = I - L``), changeover-point rounding correction
(``E_c = E + 0.5*d - delta_L``, equivalent to ``P - L`` where
``P = I + 0.5*d - delta_L``), optional zero-error correction (``E_c - E_0``),
and pass/fail evaluation against Table 6 MPE limits.

Note on OIML R 76-1 Clause A.4.4.3:
    Clause A.4.4.3 applies the changeover-point method to digital instruments that
    do not have a device displaying the weight value with a scale interval
    smaller than or equal to 0.2*e. Providing ``delta_L`` (or
    ``use_changeover=True``) applies the changeover formula
    ``P = I + 0.5*d - delta_L`` explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from oiml.mpe import VerificationStage, mpe
from oiml.parameters import AccuracyClass, ParameterValidationError, to_decimal


class ErrorCalculationError(ParameterValidationError):
    """Raised when weighing error inputs are invalid or incomplete."""


@dataclass(frozen=True)
class WeighingErrorResult:
    """Computed error metrics and MPE compliance verdict for one weighing point."""

    load_L: Decimal
    indication_I: Decimal
    raw_error_E: Decimal
    used_changeover: bool
    delta_L: Decimal | None
    pre_rounding_P: Decimal
    corrected_error_Ec: Decimal
    zero_error_E0: Decimal
    net_error: Decimal
    mpe_limit: Decimal
    is_pass: bool


def compute_pre_rounding_indication(
    indication: Decimal | int | str,
    d: Decimal | int | str,
    delta_L: Decimal | int | str,
) -> Decimal:
    """Compute pre-rounding indication ``P = I + 0.5*d - delta_L`` (Clause A.4.4.3)."""
    try:
        i_dec = to_decimal(indication, "indication")
        d_dec = to_decimal(d, "d")
        dl_dec = to_decimal(delta_L, "delta_L")
    except ParameterValidationError as exc:
        raise ErrorCalculationError(str(exc)) from exc

    if d_dec <= 0:
        raise ErrorCalculationError(f"Actual scale interval d must be > 0 (got {d_dec}).")
    if dl_dec < 0:
        raise ErrorCalculationError(f"Additional changeover load delta_L must be >= 0 (got {dl_dec}).")

    return i_dec + (Decimal("0.5") * d_dec) - dl_dec


def compute_weighing_error(
    load: Decimal | int | str,
    indication: Decimal | int | str,
    e: Decimal | int | str,
    d: Decimal | int | str,
    accuracy_class: AccuracyClass | str,
    stage: VerificationStage | str = VerificationStage.VERIFICATION,
    delta_L: Decimal | int | str | None = None,
    zero_error_E0: Decimal | int | str = Decimal("0"),
    use_changeover: bool | None = None,
) -> WeighingErrorResult:
    """Compute raw error, changeover-corrected error, and pass/fail verdict against MPE.

    Args:
        load: True conventional mass of the applied test load ``L`` (>= 0).
        indication: Displayed instrument reading ``I``.
        e: Verification scale interval (> 0).
        d: Actual scale interval (> 0).
        accuracy_class: OIML R 76-1 accuracy class (``I``..``IIII``).
        stage: ``"verification"`` or ``"in_service"``.
        delta_L: Total small weights added to reach the next changeover point.
            When provided (or when ``use_changeover=True``), computes
            ``E_c = E + 0.5*d - delta_L``.
        zero_error_E0: Initial zero error ``E_0`` to subtract from ``E_c``
            (defaults to ``0``).
        use_changeover: Explicit override. If ``None``, changeover is applied
            whenever ``delta_L`` is provided.

    Returns:
        ``WeighingErrorResult`` containing ``raw_error_E``, ``corrected_error_Ec``,
        ``net_error``, ``mpe_limit``, and ``is_pass``.
    """
    try:
        load_dec = to_decimal(load, "load")
        ind_dec = to_decimal(indication, "indication")
        e_dec = to_decimal(e, "e")
        d_dec = to_decimal(d, "d")
        e0_dec = to_decimal(zero_error_E0, "zero_error_E0")
        dl_dec = to_decimal(delta_L, "delta_L") if delta_L is not None else None
    except ParameterValidationError as exc:
        raise ErrorCalculationError(str(exc)) from exc

    if d_dec <= 0:
        raise ErrorCalculationError(f"Actual scale interval d must be > 0 (got {d_dec}).")
    if d_dec > e_dec:
        raise ErrorCalculationError(f"Actual scale interval d ({d_dec}) cannot exceed e ({e_dec}).")
    if dl_dec is not None and dl_dec < 0:
        raise ErrorCalculationError(f"Additional changeover load delta_L must be >= 0 (got {dl_dec}).")

    should_use_changeover = (dl_dec is not None) if use_changeover is None else use_changeover
    if should_use_changeover and dl_dec is None:
        raise ErrorCalculationError("delta_L is required when use_changeover=True.")

    mpe_limit = mpe(load_dec, e_dec, accuracy_class, stage)
    raw_error = ind_dec - load_dec

    if should_use_changeover:
        assert dl_dec is not None
        pre_rounding = ind_dec + (Decimal("0.5") * d_dec) - dl_dec
        corrected_error = raw_error + (Decimal("0.5") * d_dec) - dl_dec
    else:
        pre_rounding = ind_dec
        corrected_error = raw_error

    net_error = corrected_error - e0_dec
    is_pass = abs(net_error) <= mpe_limit

    return WeighingErrorResult(
        load_L=load_dec,
        indication_I=ind_dec,
        raw_error_E=raw_error,
        used_changeover=should_use_changeover,
        delta_L=dl_dec,
        pre_rounding_P=pre_rounding,
        corrected_error_Ec=corrected_error,
        zero_error_E0=e0_dec,
        net_error=net_error,
        mpe_limit=mpe_limit,
        is_pass=is_pass,
    )
