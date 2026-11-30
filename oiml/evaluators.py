"""Pure-Python OIML R 76-1 / R 76-2 test evaluators.

Each evaluator validates test-specific inputs, delegates error and MPE calculations
to ``oiml.errors`` and ``oiml.mpe``, and returns a frozen dataclass containing
computed values, the MPE applied, and the pass/fail verdict.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from oiml.errors import WeighingErrorResult, compute_pre_rounding_indication, compute_weighing_error
from oiml.mpe import VerificationStage, mpe
from oiml.parameters import AccuracyClass, MassUnit, ParameterValidationError, to_decimal, to_grams


class Verdict(str, Enum):
    """Test evaluation outcome."""

    PASS = "PASS"
    FAIL = "FAIL"
    INCOMPLETE = "INCOMPLETE"


class Direction(str, Enum):
    """Loading direction for weighing and tare performance tests."""

    ASC = "ASC"
    DESC = "DESC"


class IndicationType(str, Enum):
    """Instrument display / equilibrium type for discrimination and sensitivity."""

    DIGITAL = "digital"
    ANALOGUE = "analogue"
    NON_SELF_INDICATING = "non_self_indicating"


class RepeatabilityProtocol(str, Enum):
    """Repeatability sample-count protocol (Clause A.4.10)."""

    TYPE_EVAL = "type_eval"        # 10 repeats for all classes
    VERIFICATION = "verification"  # 6 repeats (Class I/II), 3 repeats (Class III/IIII)


class EvaluationError(ParameterValidationError):
    """Raised when test inputs violate OIML R 76-1 structural test requirements."""


def _parse_accuracy_class(value: AccuracyClass | str) -> AccuracyClass:
    if isinstance(value, AccuracyClass):
        return value
    try:
        return AccuracyClass(value)
    except ValueError as exc:
        raise EvaluationError(f"Invalid accuracy_class: {value!r}") from exc


def _parse_mass_unit(value: MassUnit | str) -> MassUnit:
    if isinstance(value, MassUnit):
        return value
    try:
        return MassUnit(value)
    except ValueError as exc:
        raise EvaluationError(f"Invalid unit: {value!r}") from exc


def _fmt_decimal(value: Decimal) -> str:
    norm = value.normalize()
    if norm == 0:
        return "0"
    text = format(norm, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _to_eval_decimal(value: Decimal | int | str, field_name: str) -> Decimal:
    try:
        return to_decimal(value, field_name)
    except ParameterValidationError as exc:
        raise EvaluationError(str(exc)) from exc


# ---------------------------------------------------------------------------
# 1. Weighing Performance (Clause 3.5, A.4.4 & Tare Weighing A.4.6.1)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WeighingPointInput:
    """Single measurement row in a weighing performance test."""

    load_L: Decimal | int | str
    indication_I: Decimal | int | str
    direction: Direction | str = Direction.ASC
    delta_L: Decimal | int | str | None = None
    tare_T: Decimal | int | str = Decimal("0")
    zero_error_E0: Decimal | int | str | None = None


@dataclass(frozen=True)
class WeighingPointResult:
    """Computed evaluation result for a single weighing point."""

    direction: Direction
    tare_T: Decimal
    error_result: WeighingErrorResult


@dataclass(frozen=True)
class WeighingPerformanceResult:
    """Aggregated result of a weighing performance test (with or without tare)."""

    point_results: tuple[WeighingPointResult, ...]
    distinct_load_steps: int
    has_tare: bool
    max_abs_error: Decimal
    mpe_used: Decimal
    verdict: Verdict
    remarks: tuple[str, ...] = ()


def find_missing_weighing_requirements(
    asc_loads: Sequence[Decimal | int | str] | set[Decimal],
    desc_loads: Sequence[Decimal | int | str] | set[Decimal],
    min_load_steps: int,
    max_capacity: Decimal | int | str | None = None,
    min_capacity: Decimal | int | str | None = None,
    unit: MassUnit | str = MassUnit.KG,
    require_both_directions: bool = True,
) -> list[str]:
    """Check OIML R 76-1 A.4.4.1 weighing load coverage and return missing-requirement remarks."""
    asc_set = {_to_eval_decimal(v, "load_L") for v in asc_loads}
    desc_set = {_to_eval_decimal(v, "load_L") for v in desc_loads}
    distinct_loads = asc_set | desc_set
    unit_enum = _parse_mass_unit(unit)
    missing: list[str] = []

    if len(distinct_loads) < min_load_steps:
        missing.append(
            f"Weighing test requires at least {min_load_steps} distinct load steps "
            f"(got {len(distinct_loads)})."
        )

    if require_both_directions and (not asc_set or not desc_set):
        missing.append("Weighing test requires both ASC (loading) and DESC (unloading) points.")

    if max_capacity is not None:
        max_dec = _to_eval_decimal(max_capacity, "max_capacity")
        if max_dec <= 0:
            raise EvaluationError("max_capacity must be > 0.")
        missing_dirs = [
            label
            for label, load_set in (("ASC", asc_set), ("DESC", desc_set))
            if max_dec not in load_set
        ]
        if missing_dirs:
            missing.append(
                f"Weighing test must include Max ({_fmt_decimal(max_dec)} {unit_enum.value}) "
                f"in both ASC and DESC (missing from {', '.join(missing_dirs)})."
            )

    if min_capacity is not None:
        min_dec = _to_eval_decimal(min_capacity, "min_capacity")
        if min_dec <= 0:
            raise EvaluationError("min_capacity must be > 0.")
        # OIML R 76-1 A.4.4.1: Min is included only if Min >= 100 mg (0.1 g).
        if to_grams(min_dec, unit_enum) >= Decimal("0.1") and min_dec not in distinct_loads:
            missing.append(
                f"Weighing test must include Min ({_fmt_decimal(min_dec)} {unit_enum.value}) "
                f"when Min >= 100 mg."
            )

    return missing


def evaluate_weighing_performance(
    points: Sequence[WeighingPointInput],
    e: Decimal | int | str,
    d: Decimal | int | str,
    accuracy_class: AccuracyClass | str,
    stage: VerificationStage | str = VerificationStage.VERIFICATION,
    zero_error_E0: Decimal | int | str = Decimal("0"),
    min_load_steps: int | None = None,
    require_both_directions: bool = True,
    max_capacity: Decimal | int | str | None = None,
    min_capacity: Decimal | int | str | None = None,
    unit: MassUnit | str = MassUnit.KG,
    strict: bool = True,
) -> WeighingPerformanceResult:
    """Evaluate ascending/descending weighing performance with or without tare.

    Per OIML R 76-1 A.4.4 / A.4.6.1:
    - Initial/type-eval weighing requires >= 10 distinct load steps (>= 5 when
      tare is active or for secondary tests, configurable via ``min_load_steps``).
    - When ``max_capacity`` / ``min_capacity`` are supplied (and tare is not active),
      loads must include ``Max`` in both ASC and DESC and ``Min`` (if ``Min >= 100 mg``).
    - When tare ``T > 0`` is present, ``load_L`` is the net load and MPE is
      evaluated against ``load_L`` (Clause 3.5.3.4).
    - When ``strict=False``, structural completeness gaps yield ``Verdict.INCOMPLETE``
      (or ``Verdict.FAIL`` if any row exceeds MPE) instead of raising ``EvaluationError``.
    """
    if not points:
        if strict:
            raise EvaluationError("At least one weighing point is required.")
        return WeighingPerformanceResult(
            point_results=(),
            distinct_load_steps=0,
            has_tare=False,
            max_abs_error=Decimal("0"),
            mpe_used=Decimal("0"),
            verdict=Verdict.INCOMPLETE,
            remarks=("At least one weighing point is required.",),
        )

    point_results: list[WeighingPointResult] = []
    asc_loads: set[Decimal] = set()
    desc_loads: set[Decimal] = set()
    distinct_loads: set[Decimal] = set()
    has_tare = False

    for pt in points:
        try:
            direction = pt.direction if isinstance(pt.direction, Direction) else Direction(pt.direction)
        except ValueError as exc:
            raise EvaluationError(f"Invalid direction {pt.direction!r}; expected 'ASC' or 'DESC'.") from exc

        tare_dec = _to_eval_decimal(pt.tare_T, "tare_T")
        if tare_dec < 0:
            raise EvaluationError(f"tare_T must be >= 0 (got {tare_dec}).")
        if tare_dec > 0:
            has_tare = True

        err_res = compute_weighing_error(
            load=pt.load_L,
            indication=pt.indication_I,
            e=e,
            d=d,
            accuracy_class=accuracy_class,
            stage=stage,
            delta_L=pt.delta_L,
            zero_error_E0=pt.zero_error_E0 if pt.zero_error_E0 is not None else zero_error_E0,
        )
        if direction == Direction.ASC:
            asc_loads.add(err_res.load_L)
        else:
            desc_loads.add(err_res.load_L)
        distinct_loads.add(err_res.load_L)
        point_results.append(WeighingPointResult(direction=direction, tare_T=tare_dec, error_result=err_res))

    required_steps = min_load_steps if min_load_steps is not None else (5 if has_tare else 10)
    missing = find_missing_weighing_requirements(
        asc_loads=asc_loads,
        desc_loads=desc_loads,
        min_load_steps=required_steps,
        max_capacity=None if has_tare else max_capacity,
        min_capacity=None if has_tare else min_capacity,
        unit=unit,
        require_both_directions=require_both_directions,
    )
    if missing and strict:
        raise EvaluationError(" ".join(missing))

    max_abs_error = max(abs(r.error_result.net_error) for r in point_results)
    mpe_used = max(r.error_result.mpe_limit for r in point_results)
    all_pass = all(r.error_result.is_pass for r in point_results)
    if not all_pass:
        verdict = Verdict.FAIL
    elif missing:
        verdict = Verdict.INCOMPLETE
    else:
        verdict = Verdict.PASS

    return WeighingPerformanceResult(
        point_results=tuple(point_results),
        distinct_load_steps=len(distinct_loads),
        has_tare=has_tare,
        max_abs_error=max_abs_error,
        mpe_used=mpe_used,
        verdict=verdict,
        remarks=tuple(missing),
    )


# ---------------------------------------------------------------------------
# 2. Eccentricity Test (Clause 3.6.2, A.4.7)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EccentricityPositionInput:
    """Single position measurement in an eccentricity test."""

    position_code: str
    load_L: Decimal | int | str
    indication_I: Decimal | int | str
    delta_L: Decimal | int | str | None = None


@dataclass(frozen=True)
class EccentricityPositionResult:
    """Computed error and verdict for one eccentric load position."""

    position_code: str
    error_result: WeighingErrorResult


@dataclass(frozen=True)
class EccentricityResult:
    """Result of an eccentricity test across off-center positions."""

    recommended_load: Decimal
    support_points: int
    required_positions: int
    position_results: tuple[EccentricityPositionResult, ...]
    max_abs_error: Decimal
    mpe_used: Decimal
    verdict: Verdict
    remarks: tuple[str, ...] = ()


def evaluate_eccentricity(
    positions: Sequence[EccentricityPositionInput],
    max_capacity: Decimal | int | str,
    e: Decimal | int | str,
    d: Decimal | int | str,
    accuracy_class: AccuracyClass | str,
    support_points: int = 4,
    stage: VerificationStage | str = VerificationStage.VERIFICATION,
    zero_error_E0: Decimal | int | str = Decimal("0"),
    max_additive_tare: Decimal | int | str = Decimal("0"),
    load_tolerance_ratio: Decimal = Decimal("0.10"),
    strict: bool = True,
) -> EccentricityResult:
    """Evaluate off-center loading errors per OIML R 76-1 Clause 3.6.2 / A.4.7.

    - Expected test load is ``(Max + T+) / 3`` (defaults to ``Max / 3``).
    - Requires at least 4 off-center positions when ``support_points <= 4``
      (4 quadrants, A.4.7.1), or ``support_points`` positions when
      ``support_points > 4`` (A.4.7.2). An optional ``CENTER`` position may
      also be included.
    - When ``strict=False``, computes all position errors and returns
      ``Verdict.INCOMPLETE`` (or ``Verdict.FAIL``) with ``remarks`` instead of
      raising ``EvaluationError`` on incomplete positions or load deviation.
    """
    max_dec = _to_eval_decimal(max_capacity, "max_capacity")
    tare_plus_dec = _to_eval_decimal(max_additive_tare, "max_additive_tare")
    if max_dec <= 0:
        raise EvaluationError("max_capacity must be > 0.")
    if tare_plus_dec < 0:
        raise EvaluationError("max_additive_tare must be >= 0.")
    if support_points < 1:
        raise EvaluationError("support_points must be >= 1.")

    required_positions = 4 if support_points <= 4 else support_points
    recommended_load = (max_dec + tare_plus_dec) / Decimal("3")

    issues: list[str] = []
    off_center_count = sum(1 for p in positions if p.position_code.strip().upper() != "CENTER")
    if off_center_count < required_positions:
        msg = (
            f"Eccentricity test with {support_points} support point(s) requires at least "
            f"{required_positions} off-center positions (got {off_center_count})."
        )
        if strict:
            raise EvaluationError(msg)
        issues.append(msg)

    min_allowed = recommended_load * (Decimal("1") - load_tolerance_ratio)
    max_allowed = recommended_load * (Decimal("1") + load_tolerance_ratio)

    results: list[EccentricityPositionResult] = []
    for pos in positions:
        load_dec = _to_eval_decimal(pos.load_L, "load_L")
        if not (min_allowed <= load_dec <= max_allowed):
            msg = (
                f"Position {pos.position_code!r} load {load_dec} deviates too far from 1/3 Max "
                f"recommended load ({recommended_load:.4f})."
            )
            if strict:
                raise EvaluationError(msg)
            issues.append(msg)
        err_res = compute_weighing_error(
            load=load_dec,
            indication=pos.indication_I,
            e=e,
            d=d,
            accuracy_class=accuracy_class,
            stage=stage,
            delta_L=pos.delta_L,
            zero_error_E0=zero_error_E0,
        )
        results.append(EccentricityPositionResult(position_code=pos.position_code, error_result=err_res))

    if not results:
        return EccentricityResult(
            recommended_load=recommended_load,
            support_points=support_points,
            required_positions=required_positions,
            position_results=(),
            max_abs_error=Decimal("0"),
            mpe_used=Decimal("0"),
            verdict=Verdict.INCOMPLETE,
            remarks=tuple(issues),
        )

    max_abs_error = max(abs(r.error_result.net_error) for r in results)
    mpe_used = max(r.error_result.mpe_limit for r in results)
    all_pass = all(r.error_result.is_pass for r in results)
    if not all_pass:
        verdict = Verdict.FAIL
    elif issues:
        verdict = Verdict.INCOMPLETE
    else:
        verdict = Verdict.PASS

    return EccentricityResult(
        recommended_load=recommended_load,
        support_points=support_points,
        required_positions=required_positions,
        position_results=tuple(results),
        max_abs_error=max_abs_error,
        mpe_used=mpe_used,
        verdict=verdict,
        remarks=tuple(issues),
    )


# ---------------------------------------------------------------------------
# 3. Repeatability Test (Clause 3.6.1, A.4.10)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RepeatabilityReadingInput:
    """Single repeated weighing measurement."""

    load_L: Decimal | int | str
    indication_I: Decimal | int | str
    delta_L: Decimal | int | str | None = None
    zero_error_E0: Decimal | int | str = Decimal("0")


@dataclass(frozen=True)
class RepeatabilityResult:
    """Result of a single repeatability series."""

    repeat_count: int
    required_repeats: int
    test_load_L: Decimal
    load_ratio_to_max: Decimal
    spread: Decimal
    max_abs_error: Decimal
    mpe_used: Decimal
    reading_results: tuple[WeighingErrorResult, ...]
    verdict: Verdict


def evaluate_repeatability(
    readings: Sequence[RepeatabilityReadingInput],
    max_capacity: Decimal | int | str,
    e: Decimal | int | str,
    d: Decimal | int | str,
    accuracy_class: AccuracyClass | str,
    stage: VerificationStage | str = VerificationStage.VERIFICATION,
    protocol: RepeatabilityProtocol | str = RepeatabilityProtocol.VERIFICATION,
) -> RepeatabilityResult:
    """Evaluate repeatability spread ``max(P_i) - min(P_i) <= |mpe|`` and individual errors.

    Required repeat counts (Clause A.4.10):
    - ``type_eval``: >= 10 repeats for all classes.
    - ``verification``: >= 6 repeats for Classes I and II; >= 3 for Classes III and IIII.
    """
    acc_class = _parse_accuracy_class(accuracy_class)
    try:
        parsed_protocol = (
            protocol if isinstance(protocol, RepeatabilityProtocol) else RepeatabilityProtocol(protocol)
        )
    except ValueError as exc:
        raise EvaluationError(f"Invalid repeatability protocol: {protocol!r}") from exc

    max_dec = _to_eval_decimal(max_capacity, "max_capacity")
    if max_dec <= 0:
        raise EvaluationError("max_capacity must be > 0.")

    if parsed_protocol == RepeatabilityProtocol.TYPE_EVAL:
        required_repeats = 10
    elif acc_class in (AccuracyClass.I, AccuracyClass.II):
        required_repeats = 6
    else:
        required_repeats = 3

    if len(readings) < required_repeats:
        raise EvaluationError(
            f"Repeatability ({parsed_protocol.value}, Class {acc_class.value}) requires at least "
            f"{required_repeats} repeats (got {len(readings)})."
        )

    distinct_loads = {_to_eval_decimal(r.load_L, "load_L") for r in readings}
    if len(distinct_loads) != 1:
        raise EvaluationError("All readings in a repeatability series must use the same test load_L.")
    test_load = next(iter(distinct_loads))
    if test_load <= 0 or test_load > max_dec:
        raise EvaluationError(f"Repeatability test load ({test_load}) must satisfy 0 < load_L <= Max ({max_dec}).")

    load_ratio = test_load / max_dec
    if load_ratio < Decimal("0.40"):
        raise EvaluationError(
            f"Repeatability test load ({test_load}) is below the typical >= 50% Max series floor (ratio={load_ratio:.2f})."
        )

    results = tuple(
        compute_weighing_error(
            load=r.load_L,
            indication=r.indication_I,
            e=e,
            d=d,
            accuracy_class=acc_class,
            stage=stage,
            delta_L=r.delta_L,
            zero_error_E0=r.zero_error_E0,
        )
        for r in readings
    )

    p_values = [res.pre_rounding_P for res in results]
    spread = max(p_values) - min(p_values)
    max_abs_error = max(abs(res.net_error) for res in results)
    mpe_used = results[0].mpe_limit

    passed = (spread <= mpe_used) and all(res.is_pass for res in results)
    return RepeatabilityResult(
        repeat_count=len(results),
        required_repeats=required_repeats,
        test_load_L=test_load,
        load_ratio_to_max=load_ratio,
        spread=spread,
        max_abs_error=max_abs_error,
        mpe_used=mpe_used,
        reading_results=results,
        verdict=Verdict.PASS if passed else Verdict.FAIL,
    )


# ---------------------------------------------------------------------------
# 4. Discrimination Test (Clause 3.8, A.4.8)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DiscriminationCheckInput:
    """Single base-load discrimination test observation."""

    base_load_L: Decimal | int | str
    extra_load_added: Decimal | int | str
    indication_before_I: Decimal | int | str | None = None
    indication_after_I: Decimal | int | str | None = None
    displacement_mm: Decimal | int | str | None = None
    full_mpe_displacement_mm: Decimal | int | str | None = None


@dataclass(frozen=True)
class DiscriminationCheckResult:
    """Computed discrimination outcome for one base load."""

    base_load_L: Decimal
    extra_load_added: Decimal
    mpe_at_load: Decimal
    observed_change: Decimal
    is_pass: bool


@dataclass(frozen=True)
class DiscriminationResult:
    """Aggregated discrimination test result."""

    indication_type: IndicationType
    check_results: tuple[DiscriminationCheckResult, ...]
    mpe_used: Decimal
    verdict: Verdict


def evaluate_discrimination(
    checks: Sequence[DiscriminationCheckInput],
    indication_type: IndicationType | str,
    e: Decimal | int | str,
    d: Decimal | int | str,
    accuracy_class: AccuracyClass | str,
    stage: VerificationStage | str = VerificationStage.VERIFICATION,
    min_checks: int = 3,
) -> DiscriminationResult:
    """Evaluate discrimination per OIML R 76-1 Clause 3.8 / A.4.8.

    - ``digital`` (3.8.2.2 / A.4.8.2): ``extra_load_added == 1.4*d`` must change
      display by ``1*d``.
    - ``analogue`` (3.8.2.1): ``extra_load_added == |mpe|`` must produce
      permanent displacement ``>= 0.7 * full_mpe_displacement_mm``.
    - ``non_self_indicating`` (3.8.1): ``extra_load_added == 0.4*|mpe|`` must
      produce visible movement (``displacement_mm > 0``).
    """
    try:
        ind_type = (
            indication_type if isinstance(indication_type, IndicationType) else IndicationType(indication_type)
        )
    except ValueError as exc:
        raise EvaluationError(f"Invalid indication_type: {indication_type!r}") from exc

    if len(checks) < min_checks:
        raise EvaluationError(f"Discrimination test requires at least {min_checks} base loads (got {len(checks)}).")

    e_dec = _to_eval_decimal(e, "e")
    d_dec = _to_eval_decimal(d, "d")
    if d_dec <= 0:
        raise EvaluationError("Actual scale interval d must be > 0.")

    results: list[DiscriminationCheckResult] = []
    for chk in checks:
        base_load = _to_eval_decimal(chk.base_load_L, "base_load_L")
        extra = _to_eval_decimal(chk.extra_load_added, "extra_load_added")
        mpe_val = mpe(base_load, e_dec, accuracy_class, stage)

        if ind_type == IndicationType.DIGITAL:
            if chk.indication_before_I is None or chk.indication_after_I is None:
                raise EvaluationError("Digital discrimination requires indication_before_I and indication_after_I.")
            before = _to_eval_decimal(chk.indication_before_I, "indication_before_I")
            after = _to_eval_decimal(chk.indication_after_I, "indication_after_I")
            expected_extra = Decimal("1.4") * d_dec
            delta_i = after - before
            passed = (extra <= expected_extra) and (extra > Decimal("0")) and (delta_i == d_dec)
            results.append(
                DiscriminationCheckResult(
                    base_load_L=base_load,
                    extra_load_added=extra,
                    mpe_at_load=mpe_val,
                    observed_change=delta_i,
                    is_pass=passed,
                )
            )
        elif ind_type == IndicationType.ANALOGUE:
            if chk.displacement_mm is None or chk.full_mpe_displacement_mm is None:
                raise EvaluationError(
                    "Analogue discrimination requires displacement_mm and full_mpe_displacement_mm."
                )
            disp = _to_eval_decimal(chk.displacement_mm, "displacement_mm")
            full_disp = _to_eval_decimal(chk.full_mpe_displacement_mm, "full_mpe_displacement_mm")
            if full_disp <= 0:
                raise EvaluationError("full_mpe_displacement_mm must be > 0.")
            passed = (extra <= mpe_val) and (disp >= Decimal("0.7") * full_disp)
            results.append(
                DiscriminationCheckResult(
                    base_load_L=base_load,
                    extra_load_added=extra,
                    mpe_at_load=mpe_val,
                    observed_change=disp,
                    is_pass=passed,
                )
            )
        else:
            if chk.displacement_mm is None:
                raise EvaluationError("Non-self-indicating discrimination requires displacement_mm.")
            disp = _to_eval_decimal(chk.displacement_mm, "displacement_mm")
            expected_extra = Decimal("0.4") * mpe_val
            passed = (extra <= expected_extra) and (extra > Decimal("0")) and (disp > Decimal("0"))
            results.append(
                DiscriminationCheckResult(
                    base_load_L=base_load,
                    extra_load_added=extra,
                    mpe_at_load=mpe_val,
                    observed_change=disp,
                    is_pass=passed,
                )
            )

    mpe_used = max(r.mpe_at_load for r in results)
    verdict = Verdict.PASS if all(r.is_pass for r in results) else Verdict.FAIL
    return DiscriminationResult(
        indication_type=ind_type,
        check_results=tuple(results),
        mpe_used=mpe_used,
        verdict=verdict,
    )


# ---------------------------------------------------------------------------
# 5. Zero-Setting & Tare Test (Clauses 4.5, 4.6, A.4.2, A.4.6)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ZeroSettingInput:
    """Single zero-setting / zero-indicator accuracy check."""

    preload_L: Decimal | int | str = Decimal("0")
    indication_I: Decimal | int | str = Decimal("0")
    delta_L: Decimal | int | str | None = Decimal("0")


@dataclass(frozen=True)
class TareSettingInput:
    """Single tare-balancing accuracy check (Clause A.4.6.2)."""

    tare_load_T: Decimal | int | str
    indication_I: Decimal | int | str = Decimal("0")
    delta_L: Decimal | int | str | None = Decimal("0")


@dataclass(frozen=True)
class ZeroSettingCheckResult:
    """Computed zero-setting error and pass/fail."""

    zero_error_E0: Decimal
    limit: Decimal
    is_pass: bool


@dataclass(frozen=True)
class TareSettingCheckResult:
    """Computed tare-setting error and pass/fail."""

    tare_load_T: Decimal
    tare_error_ET: Decimal
    limit: Decimal
    is_pass: bool


@dataclass(frozen=True)
class ZeroAndTareResult:
    """Combined outcome of zero-setting accuracy, tare-setting accuracy, and tare weighing."""

    accuracy_limit: Decimal
    zero_results: tuple[ZeroSettingCheckResult, ...]
    tare_setting_results: tuple[TareSettingCheckResult, ...]
    tare_weighing_result: WeighingPerformanceResult | None
    max_zero_error: Decimal | None
    max_tare_setting_error: Decimal | None
    mpe_used: Decimal
    verdict: Verdict
    tare_limit: Decimal = Decimal("0")
    zero_verdict: Verdict = Verdict.PASS
    tare_verdict: Verdict = Verdict.PASS
    tare_remarks: tuple[str, ...] = ()


def compute_zero_and_tare_limits(
    e: Decimal | int | str,
    d: Decimal | int | str,
    is_mechanical_digital: bool = False,
) -> tuple[Decimal, Decimal]:
    """Return ``(zero_setting_limit, tare_balance_limit)`` per Clauses 4.5.2 and 4.6.3.

    - Zero-setting accuracy limit (Clause 4.5.2): ``0.25 * e``.
    - Tare-balancing accuracy limit (Clause 4.6.3): ``0.5 * d`` for mechanical
      instruments with digital indication; ``0.25 * e`` for electronic and all
      analogue-indicating instruments.
    """
    e_dec = _to_eval_decimal(e, "e")
    d_dec = _to_eval_decimal(d, "d")
    if e_dec <= 0 or d_dec <= 0:
        raise EvaluationError("e and d must be > 0.")
    zero_limit = Decimal("0.25") * e_dec
    tare_limit = Decimal("0.5") * d_dec if is_mechanical_digital else Decimal("0.25") * e_dec
    return zero_limit, tare_limit


def evaluate_zero_setting_and_tare(
    zero_checks: Sequence[ZeroSettingInput],
    e: Decimal | int | str,
    d: Decimal | int | str,
    accuracy_class: AccuracyClass | str,
    stage: VerificationStage | str = VerificationStage.VERIFICATION,
    has_auxiliary_device: bool = False,
    is_mechanical_digital: bool = False,
    tare_setting_checks: Sequence[TareSettingInput] = (),
    tare_weighing_points: Sequence[WeighingPointInput] = (),
    tare_require_both_directions: bool = True,
    strict: bool = True,
) -> ZeroAndTareResult:
    """Evaluate zero-setting accuracy, tare-setting accuracy, and optional net weighing with tare.

    - Zero-setting accuracy tolerance (Clause 4.5.2): ``0.25 * e``.
    - Tare-balancing accuracy tolerance (Clause 4.6.3): ``0.5 * d`` when
      ``is_mechanical_digital=True``, otherwise ``0.25 * e``.
    - Note: ``has_auxiliary_device`` is retained only for signature compatibility
      and does not alter the Clause 4.5.2 / 4.6.3 limits.
    - If ``tare_weighing_points`` are supplied, evaluates net loads against Table 6 MPE.
    """
    _ = has_auxiliary_device  # Not used for Clause 4.5.2 / 4.6.3 accuracy limits.
    if strict and not zero_checks:
        raise EvaluationError("At least one zero-setting check is required.")

    e_dec = _to_eval_decimal(e, "e")
    d_dec = _to_eval_decimal(d, "d")
    zero_limit, tare_limit = compute_zero_and_tare_limits(
        e_dec, d_dec, is_mechanical_digital=is_mechanical_digital
    )

    zero_results: list[ZeroSettingCheckResult] = []
    for z in zero_checks:
        preload = _to_eval_decimal(z.preload_L, "preload_L")
        p0 = (
            compute_pre_rounding_indication(z.indication_I, d_dec, z.delta_L)
            if z.delta_L is not None
            else _to_eval_decimal(z.indication_I, "indication_I")
        )
        e0 = p0 - preload
        zero_results.append(
            ZeroSettingCheckResult(
                zero_error_E0=e0,
                limit=zero_limit,
                is_pass=abs(e0) <= zero_limit,
            )
        )

    tare_setting_results: list[TareSettingCheckResult] = []
    for t in tare_setting_checks:
        tare_load = _to_eval_decimal(t.tare_load_T, "tare_load_T")
        if tare_load <= 0:
            raise EvaluationError(f"tare_load_T must be > 0 (got {tare_load}).")
        pt = (
            compute_pre_rounding_indication(t.indication_I, d_dec, t.delta_L)
            if t.delta_L is not None
            else _to_eval_decimal(t.indication_I, "indication_I")
        )
        tare_setting_results.append(
            TareSettingCheckResult(
                tare_load_T=tare_load,
                tare_error_ET=pt,
                limit=tare_limit,
                is_pass=abs(pt) <= tare_limit,
            )
        )

    tare_weighing_res: WeighingPerformanceResult | None = None
    if tare_weighing_points:
        tare_weighing_res = evaluate_weighing_performance(
            points=tare_weighing_points,
            e=e_dec,
            d=d_dec,
            accuracy_class=accuracy_class,
            stage=stage,
            min_load_steps=5,
            require_both_directions=tare_require_both_directions,
            strict=strict,
        )

    if not zero_results:
        zero_verdict = Verdict.INCOMPLETE
        max_zero: Decimal | None = None
    elif all(r.is_pass for r in zero_results):
        zero_verdict = Verdict.PASS
        max_zero = max(abs(r.zero_error_E0) for r in zero_results)
    else:
        zero_verdict = Verdict.FAIL
        max_zero = max(abs(r.zero_error_E0) for r in zero_results)

    tare_remarks: tuple[str, ...] = tare_weighing_res.remarks if tare_weighing_res else ()
    if not tare_setting_results and tare_weighing_res is None:
        tare_verdict = Verdict.INCOMPLETE
    elif (tare_setting_results and not all(r.is_pass for r in tare_setting_results)) or (
        tare_weighing_res is not None and tare_weighing_res.verdict == Verdict.FAIL
    ):
        tare_verdict = Verdict.FAIL
    elif tare_weighing_res is not None and tare_weighing_res.verdict == Verdict.INCOMPLETE:
        tare_verdict = Verdict.INCOMPLETE
    else:
        tare_verdict = Verdict.PASS

    max_tare = (
        max(abs(r.tare_error_ET) for r in tare_setting_results) if tare_setting_results else None
    )
    mpe_used = tare_weighing_res.mpe_used if tare_weighing_res is not None else tare_limit

    if Verdict.FAIL in (zero_verdict, tare_verdict):
        overall_verdict = Verdict.FAIL
    elif Verdict.INCOMPLETE in (zero_verdict, tare_verdict):
        overall_verdict = Verdict.INCOMPLETE
    else:
        overall_verdict = Verdict.PASS

    return ZeroAndTareResult(
        accuracy_limit=zero_limit,
        tare_limit=tare_limit,
        zero_results=tuple(zero_results),
        tare_setting_results=tuple(tare_setting_results),
        tare_weighing_result=tare_weighing_res,
        max_zero_error=max_zero,
        max_tare_setting_error=max_tare,
        mpe_used=mpe_used,
        verdict=overall_verdict,
        zero_verdict=zero_verdict,
        tare_verdict=tare_verdict,
        tare_remarks=tare_remarks,
    )


# ---------------------------------------------------------------------------
# 6. Sensitivity Test (Clause 6.1, A.4.9 — non-self-indicating instruments)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SensitivityCheckInput:
    """Single load sensitivity measurement on a non-self-indicating instrument."""

    base_load_L: Decimal | int | str
    extra_load_added: Decimal | int | str
    midpoint_before_mm: Decimal | int | str
    midpoint_after_mm: Decimal | int | str
    min_required_displacement_mm: Decimal | int | str


@dataclass(frozen=True)
class SensitivityCheckResult:
    """Computed linear displacement and verdict for one sensitivity load."""

    base_load_L: Decimal
    extra_load_added: Decimal
    mpe_at_load: Decimal
    displacement_mm: Decimal
    min_required_displacement_mm: Decimal
    is_pass: bool


@dataclass(frozen=True)
class SensitivityResult:
    """Aggregated sensitivity test result (Clause 6.1, A.4.9)."""

    check_results: tuple[SensitivityCheckResult, ...]
    mpe_used: Decimal
    verdict: Verdict
    remarks: tuple[str, ...] = ()


def evaluate_sensitivity(
    checks: Sequence[SensitivityCheckInput],
    e: Decimal | int | str,
    accuracy_class: AccuracyClass | str,
    stage: VerificationStage | str = VerificationStage.VERIFICATION,
    min_extra_load_floor: Decimal | int | str = Decimal("0"),
    strict: bool = True,
) -> SensitivityResult:
    """Evaluate sensitivity of a non-self-indicating instrument (Clause 6.1, A.4.9).

    Requires at least 2 distinct base loads (e.g., 0 and Max). For each check,
    an extra load equal to ``max(|mpe(L)|, min_extra_load_floor)`` (e.g. >= 1 mg)
    must produce a permanent midpoint displacement >= ``min_required_displacement_mm``.
    """
    issues: list[str] = []
    distinct_loads = {_to_eval_decimal(c.base_load_L, "base_load_L") for c in checks}
    if len(distinct_loads) < 2:
        msg = "Sensitivity test requires at least 2 different base loads (e.g., 0 and Max)."
        if strict:
            raise EvaluationError(msg)
        issues.append(msg)

    e_dec = _to_eval_decimal(e, "e")
    floor_dec = _to_eval_decimal(min_extra_load_floor, "min_extra_load_floor")
    if floor_dec < 0:
        raise EvaluationError("min_extra_load_floor must be >= 0.")

    results: list[SensitivityCheckResult] = []
    for chk in checks:
        base_load = _to_eval_decimal(chk.base_load_L, "base_load_L")
        extra = _to_eval_decimal(chk.extra_load_added, "extra_load_added")
        before_mm = _to_eval_decimal(chk.midpoint_before_mm, "midpoint_before_mm")
        after_mm = _to_eval_decimal(chk.midpoint_after_mm, "midpoint_after_mm")
        min_disp = _to_eval_decimal(chk.min_required_displacement_mm, "min_required_displacement_mm")

        if min_disp <= 0:
            raise EvaluationError("min_required_displacement_mm must be > 0.")

        mpe_val = mpe(base_load, e_dec, accuracy_class, stage)
        expected_extra = max(mpe_val, floor_dec)
        displacement = abs(after_mm - before_mm)
        passed = (extra <= expected_extra) and (extra > Decimal("0")) and (displacement >= min_disp)

        results.append(
            SensitivityCheckResult(
                base_load_L=base_load,
                extra_load_added=extra,
                mpe_at_load=mpe_val,
                displacement_mm=displacement,
                min_required_displacement_mm=min_disp,
                is_pass=passed,
            )
        )

    if not results:
        return SensitivityResult(
            check_results=(),
            mpe_used=Decimal("0"),
            verdict=Verdict.INCOMPLETE,
            remarks=tuple(issues),
        )

    mpe_used = max(r.mpe_at_load for r in results)
    all_pass = all(r.is_pass for r in results)
    if not all_pass:
        verdict = Verdict.FAIL
    elif issues:
        verdict = Verdict.INCOMPLETE
    else:
        verdict = Verdict.PASS

    return SensitivityResult(
        check_results=tuple(results),
        mpe_used=mpe_used,
        verdict=verdict,
        remarks=tuple(issues),
    )
