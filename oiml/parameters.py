"""Pure-Python OIML R 76-1 instrument parameter & classification rules.

This module has zero Django dependencies and uses exact ``Decimal`` arithmetic
to implement OIML R 76-1 (2006) Table 3, Clause 3.4, and Clause 4.2.2.2 rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum


class AccuracyClass(str, Enum):
    """OIML R 76-1 accuracy classes (Clause 3.1)."""

    I = "I"
    II = "II"
    III = "III"
    IIII = "IIII"


class MassUnit(str, Enum):
    """Standard metric mass units supported for NAWI parameters."""

    MG = "mg"
    G = "g"
    KG = "kg"
    T = "t"


_UNIT_TO_GRAMS: dict[MassUnit, Decimal] = {
    MassUnit.MG: Decimal("0.001"),
    MassUnit.G: Decimal("1"),
    MassUnit.KG: Decimal("1000"),
    MassUnit.T: Decimal("1000000"),
}

_ALLOWED_INTERVAL_MANTISSAS = frozenset({1, 2, 5})


class ParameterValidationError(ValueError):
    """Raised when an instrument parameter cannot be evaluated."""


@dataclass(frozen=True)
class ClassRule:
    """Single row of OIML R 76-1 Table 3 (Classification of instruments)."""

    accuracy_class: AccuracyClass
    e_min_g: Decimal
    e_max_g: Decimal | None
    n_min: int
    n_max: int | None
    min_capacity_factor: int


# OIML R 76-1 (2006), Table 3 — Classification of instruments
_TABLE_3_RULES: tuple[ClassRule, ...] = (
    ClassRule(
        accuracy_class=AccuracyClass.I,
        e_min_g=Decimal("0.001"),
        e_max_g=None,
        n_min=50_000,
        n_max=None,
        min_capacity_factor=100,
    ),
    ClassRule(
        accuracy_class=AccuracyClass.II,
        e_min_g=Decimal("0.001"),
        e_max_g=Decimal("0.05"),
        n_min=100,
        n_max=100_000,
        min_capacity_factor=20,
    ),
    ClassRule(
        accuracy_class=AccuracyClass.II,
        e_min_g=Decimal("0.1"),
        e_max_g=None,
        n_min=5_000,
        n_max=100_000,
        min_capacity_factor=50,
    ),
    ClassRule(
        accuracy_class=AccuracyClass.III,
        e_min_g=Decimal("0.1"),
        e_max_g=Decimal("2"),
        n_min=100,
        n_max=10_000,
        min_capacity_factor=20,
    ),
    ClassRule(
        accuracy_class=AccuracyClass.III,
        e_min_g=Decimal("5"),
        e_max_g=None,
        n_min=500,
        n_max=10_000,
        min_capacity_factor=20,
    ),
    ClassRule(
        accuracy_class=AccuracyClass.IIII,
        e_min_g=Decimal("5"),
        e_max_g=None,
        n_min=100,
        n_max=1_000,
        min_capacity_factor=10,
    ),
)


@dataclass(frozen=True)
class InstrumentParameters:
    """Metrological parameters of a Non-Automatic Weighing Instrument (NAWI)."""

    accuracy_class: AccuracyClass
    max_capacity: Decimal
    min_capacity: Decimal
    d: Decimal
    e: Decimal
    unit: MassUnit = MassUnit.KG
    has_auxiliary_device: bool = False
    is_multi_interval: bool = False
    is_grading_instrument: bool = False


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of validating a set of NAWI metrological parameters."""

    is_valid: bool
    n: int | None
    errors: tuple[str, ...]
    rule_applied: ClassRule | None = None


def to_decimal(value: Decimal | int | str, field_name: str = "value") -> Decimal:
    """Convert numeric input to a finite Decimal or raise ParameterValidationError."""
    if isinstance(value, float):
        raise ParameterValidationError(
            f"{field_name} must be Decimal, int, or str (not float) to preserve exact precision."
        )
    try:
        dec = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ParameterValidationError(f"Invalid numeric value for {field_name}: {value!r}") from exc
    if not dec.is_finite():
        raise ParameterValidationError(f"{field_name} must be finite.")
    return dec


def to_grams(value: Decimal, unit: MassUnit) -> Decimal:
    """Convert a mass value in ``unit`` to grams using exact decimal scaling."""
    dec = to_decimal(value, "value")
    return (dec * _UNIT_TO_GRAMS[unit]).normalize()


def _normalized_mantissa(value: Decimal) -> int | None:
    """Return the integer mantissa (with trailing zeros stripped) if positive, else None."""
    if value <= 0:
        return None
    normalized = value.normalize()
    sign, digits, _ = normalized.as_tuple()
    if sign != 0 or not digits:
        return None
    return int("".join(str(d) for d in digits))


def is_valid_scale_interval_form(interval: Decimal) -> bool:
    """Return True if ``interval`` equals 1*10^k, 2*10^k, or 5*10^k (Clause 4.2.2.2)."""
    dec = to_decimal(interval, "interval")
    mantissa = _normalized_mantissa(dec)
    return mantissa in _ALLOWED_INTERVAL_MANTISSAS


def is_power_of_ten_kg(interval: Decimal, unit: MassUnit) -> bool:
    """Return True if ``interval`` equals 10^k kg for some integer k (Clause 3.4.2)."""
    grams = to_grams(interval, unit)
    return _normalized_mantissa(grams) == 1


def compute_n(max_capacity: Decimal, e: Decimal) -> int:
    """Compute the number of verification scale intervals ``n = Max / e``.

    Raises ``ParameterValidationError`` if ``max_capacity`` or ``e`` is non-positive
    or if ``max_capacity`` is not an exact integer multiple of ``e``.
    """
    max_dec = to_decimal(max_capacity, "max_capacity")
    e_dec = to_decimal(e, "e")

    if max_dec <= 0:
        raise ParameterValidationError("max_capacity must be greater than zero.")
    if e_dec <= 0:
        raise ParameterValidationError("Verification scale interval e must be greater than zero.")
    if max_dec % e_dec != 0:
        raise ParameterValidationError(
            f"max_capacity ({max_dec}) must be an exact integer multiple of e ({e_dec})."
        )
    return int(max_dec // e_dec)


def get_class_rule(accuracy_class: AccuracyClass, e: Decimal, unit: MassUnit) -> ClassRule:
    """Return the matching OIML R 76-1 Table 3 rule for ``accuracy_class`` and ``e``.

    Raises ``ParameterValidationError`` if ``e`` is invalid or outside the allowed
    verification scale interval range for the accuracy class.
    """
    e_dec = to_decimal(e, "e")
    if e_dec <= 0:
        raise ParameterValidationError("Verification scale interval e must be greater than zero.")

    e_grams = to_grams(e_dec, unit)
    for rule in _TABLE_3_RULES:
        if rule.accuracy_class != accuracy_class:
            continue
        if e_grams < rule.e_min_g:
            continue
        if rule.e_max_g is not None and e_grams > rule.e_max_g:
            continue
        return rule

    raise ParameterValidationError(
        f"Verification scale interval e={e_dec} {unit.value} ({e_grams} g) is outside "
        f"the permitted Table 3 range for Class {accuracy_class.value}."
    )


def validate_d_e_relationship(
    accuracy_class: AccuracyClass,
    d: Decimal,
    e: Decimal,
    unit: MassUnit,
    has_auxiliary_device: bool = False,
    is_multi_interval: bool = False,
) -> list[str]:
    """Validate OIML R 76-1 Clause 3.4 & 4.2.2.2 rules relating ``d`` and ``e``."""
    errors: list[str] = []
    d_dec = to_decimal(d, "d")
    e_dec = to_decimal(e, "e")

    if d_dec <= 0:
        errors.append("Actual scale interval d must be greater than zero.")
    elif not is_valid_scale_interval_form(d_dec):
        errors.append(f"Actual scale interval d ({d_dec}) must be in the form 1*10^k, 2*10^k, or 5*10^k.")

    if e_dec <= 0:
        errors.append("Verification scale interval e must be greater than zero.")
    elif not is_valid_scale_interval_form(e_dec):
        errors.append(f"Verification scale interval e ({e_dec}) must be in the form 1*10^k, 2*10^k, or 5*10^k.")

    if errors:
        return errors

    if not has_auxiliary_device:
        if e_dec != d_dec:
            errors.append(
                f"Without an auxiliary indicating device, e ({e_dec}) must equal d ({d_dec}) (Clause 3.4.1)."
            )
        return errors

    # Rules when an auxiliary indicating device is fitted (Clause 3.4.2)
    if accuracy_class not in (AccuracyClass.I, AccuracyClass.II):
        errors.append(
            f"Auxiliary indicating devices are permitted only for Classes I and II, not Class {accuracy_class.value}."
        )
    if is_multi_interval:
        errors.append("Auxiliary indicating devices are not permitted on multi-interval instruments (Clause 3.4.2).")

    d_grams = to_grams(d_dec, unit)
    e_grams = to_grams(e_dec, unit)

    if d_grams < Decimal("0.001"):
        if accuracy_class == AccuracyClass.I:
            if e_grams != Decimal("0.001"):
                errors.append(
                    "For Class I instruments with d < 1 mg, verification scale interval e must be 1 mg (Clause 3.4.2)."
                )
        else:
            errors.append(f"d < 1 mg is not valid for Class {accuracy_class.value}.")
    else:
        if not (d_dec < e_dec <= Decimal("10") * d_dec):
            errors.append(
                f"With an auxiliary indicating device, d < e <= 10*d is required (got d={d_dec}, e={e_dec})."
            )
        if not is_power_of_ten_kg(e_dec, unit):
            errors.append(
                f"With an auxiliary indicating device, e ({e_dec} {unit.value}) must be of the form 10^k kg (Clause 3.4.2)."
            )

    return errors


def validate_class_n_limits(
    accuracy_class: AccuracyClass,
    n: int,
    e: Decimal,
    unit: MassUnit,
    d: Decimal | None = None,
) -> list[str]:
    """Validate ``n = Max / e`` against OIML R 76-1 Table 3 limits for ``accuracy_class``."""
    errors: list[str] = []
    if n <= 0:
        return ["Number of verification scale intervals n must be positive."]

    try:
        rule = get_class_rule(accuracy_class, e, unit)
    except ParameterValidationError as exc:
        return [str(exc)]

    # Table 3 note: Class I instruments with d < 0.1 mg may have n < 50 000.
    class_i_sub_tenth_mg = (
        accuracy_class == AccuracyClass.I
        and d is not None
        and to_grams(d, unit) < Decimal("0.0001")
    )

    if not class_i_sub_tenth_mg and n < rule.n_min:
        errors.append(
            f"Class {accuracy_class.value} with e={e} {unit.value} requires n >= {rule.n_min} (got n={n})."
        )
    if rule.n_max is not None and n > rule.n_max:
        errors.append(
            f"Class {accuracy_class.value} with e={e} {unit.value} requires n <= {rule.n_max} (got n={n})."
        )

    return errors


def compute_min_capacity_limit(
    accuracy_class: AccuracyClass,
    e: Decimal,
    d: Decimal,
    unit: MassUnit,
    has_auxiliary_device: bool = False,
    is_grading_instrument: bool = False,
) -> Decimal:
    """Compute the Table 3 / Clause 3.4.3 lower limit for ``Min`` in ``unit``."""
    rule = get_class_rule(accuracy_class, e, unit)
    factor = 5 if is_grading_instrument else rule.min_capacity_factor
    base_interval = to_decimal(d, "d") if has_auxiliary_device else to_decimal(e, "e")
    return Decimal(factor) * base_interval


def validate_min_capacity(
    min_capacity: Decimal,
    max_capacity: Decimal,
    accuracy_class: AccuracyClass,
    e: Decimal,
    d: Decimal,
    unit: MassUnit,
    has_auxiliary_device: bool = False,
    is_grading_instrument: bool = False,
) -> list[str]:
    """Validate ``Min`` against Table 3 lower limits and ``Max``."""
    errors: list[str] = []
    min_dec = to_decimal(min_capacity, "min_capacity")
    max_dec = to_decimal(max_capacity, "max_capacity")

    if min_dec <= 0:
        errors.append("min_capacity must be greater than zero.")
        return errors

    if min_dec >= max_dec:
        errors.append(f"min_capacity ({min_dec}) must be less than max_capacity ({max_dec}).")

    try:
        min_limit = compute_min_capacity_limit(
            accuracy_class=accuracy_class,
            e=e,
            d=d,
            unit=unit,
            has_auxiliary_device=has_auxiliary_device,
            is_grading_instrument=is_grading_instrument,
        )
    except ParameterValidationError as exc:
        errors.append(str(exc))
        return errors

    if min_dec < min_limit:
        errors.append(
            f"min_capacity ({min_dec} {unit.value}) is below the Class {accuracy_class.value} "
            f"minimum limit of {min_limit} {unit.value}."
        )

    return errors


def validate_instrument_parameters(params: InstrumentParameters) -> ValidationResult:
    """Run all OIML R 76-1 Table 3, Clause 3.4, and Clause 4.2.2.2 checks."""
    errors: list[str] = []
    n_value: int | None = None
    rule: ClassRule | None = None

    errors.extend(
        validate_d_e_relationship(
            accuracy_class=params.accuracy_class,
            d=params.d,
            e=params.e,
            unit=params.unit,
            has_auxiliary_device=params.has_auxiliary_device,
            is_multi_interval=params.is_multi_interval,
        )
    )

    try:
        n_value = compute_n(params.max_capacity, params.e)
    except ParameterValidationError as exc:
        errors.append(str(exc))

    try:
        rule = get_class_rule(params.accuracy_class, params.e, params.unit)
    except ParameterValidationError as exc:
        errors.append(str(exc))

    if n_value is not None and rule is not None:
        errors.extend(
            validate_class_n_limits(
                accuracy_class=params.accuracy_class,
                n=n_value,
                e=params.e,
                unit=params.unit,
                d=params.d,
            )
        )

    errors.extend(
        validate_min_capacity(
            min_capacity=params.min_capacity,
            max_capacity=params.max_capacity,
            accuracy_class=params.accuracy_class,
            e=params.e,
            d=params.d,
            unit=params.unit,
            has_auxiliary_device=params.has_auxiliary_device,
            is_grading_instrument=params.is_grading_instrument,
        )
    )

    # Deduplicate while preserving order
    unique_errors = tuple(dict.fromkeys(errors))
    return ValidationResult(
        is_valid=len(unique_errors) == 0,
        n=n_value,
        errors=unique_errors,
        rule_applied=rule,
    )
