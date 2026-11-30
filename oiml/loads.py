"""Pure-Python OIML R 76-1 test load point proposal utilities.

Generates standard ascending/descending weighing test load schedules per
OIML R 76-1 Clause A.4.4.1, including Min, 1/2 Max, Max, Table 6 MPE changeover
thresholds, and evenly distributed intermediate multiples of ``e``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from oiml.mpe import _TABLE_6_BANDS
from oiml.parameters import AccuracyClass, ParameterValidationError, to_decimal


class LoadProposalError(ParameterValidationError):
    """Raised when standard load points cannot be proposed for the given inputs."""


@dataclass(frozen=True)
class ProposedLoadPoint:
    """Single proposed weighing load with its metrological rationale."""

    load_L: Decimal
    label: str


@dataclass(frozen=True)
class ScheduledLoadRow:
    """Single ASC/DESC row in a proposed weighing schedule."""

    step_order: int
    direction: str  # "ASC" or "DESC"
    load_L: Decimal
    label: str


def _parse_accuracy_class(value: AccuracyClass | str) -> AccuracyClass:
    if isinstance(value, AccuracyClass):
        return value
    try:
        return AccuracyClass(value)
    except ValueError as exc:
        raise LoadProposalError(f"Invalid accuracy_class: {value!r}") from exc


def _quantize_to_e(value: Decimal, e: Decimal) -> Decimal:
    """Round ``value`` to the nearest exact multiple of ``e``."""
    steps = (value / e).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return steps * e


def _changeover_multiples(acc_class: AccuracyClass) -> tuple[Decimal, ...]:
    """Return the internal Table 6 band transition multiples of ``e`` for ``acc_class``."""
    bands = _TABLE_6_BANDS[acc_class]
    return tuple(b.high_e for b in bands[:-1] if b.high_e is not None)


def propose_test_loads(
    max_capacity: Decimal | int | str,
    min_capacity: Decimal | int | str,
    e: Decimal | int | str,
    accuracy_class: AccuracyClass | str,
    num_steps: int = 10,
    include_zero: bool = False,
) -> tuple[ProposedLoadPoint, ...]:
    """Propose sorted OIML R 76-1 weighing test loads from ``Max``, ``Min``, and ``e``.

    Includes:
    - ``0`` (optional, when ``include_zero=True``)
    - ``Min``
    - Table 6 MPE changeover loads (e.g., ``500*e`` and ``2000*e`` for Class III)
      when they fall strictly between ``Min`` and ``Max``
    - ``1/2 Max`` (quantized to the nearest multiple of ``e``)
    - ``Max``
    - Evenly spaced intermediate multiples of ``e`` to reach ``num_steps`` distinct points.
    """
    try:
        max_dec = to_decimal(max_capacity, "max_capacity")
        min_dec = to_decimal(min_capacity, "min_capacity")
        e_dec = to_decimal(e, "e")
    except ParameterValidationError as exc:
        raise LoadProposalError(str(exc)) from exc

    acc_class = _parse_accuracy_class(accuracy_class)

    if e_dec <= 0:
        raise LoadProposalError(f"Verification scale interval e must be > 0 (got {e_dec}).")
    if min_dec <= 0:
        raise LoadProposalError(f"min_capacity must be > 0 (got {min_dec}).")
    if max_dec <= min_dec:
        raise LoadProposalError(f"max_capacity ({max_dec}) must be greater than min_capacity ({min_dec}).")
    if num_steps < 2:
        raise LoadProposalError(f"num_steps must be >= 2 (got {num_steps}).")

    anchors: dict[Decimal, list[str]] = {}

    def add_anchor(val: Decimal, label: str) -> None:
        if val < min_dec or val > max_dec:
            return
        anchors.setdefault(val, []).append(label)

    add_anchor(min_dec, "Min")

    for mult in _changeover_multiples(acc_class):
        co_load = mult * e_dec
        if min_dec < co_load < max_dec:
            add_anchor(co_load, f"MPE changeover ({int(mult)}e)")

    half_max = _quantize_to_e(max_dec / Decimal("2"), e_dec)
    if min_dec < half_max < max_dec:
        add_anchor(half_max, "1/2 Max")

    add_anchor(max_dec, "Max")

    # Fill largest intervals using midpoints quantized to multiples of e until num_steps reached.
    sorted_loads = sorted(anchors.keys())
    target_non_zero = num_steps - (1 if include_zero else 0)

    while len(sorted_loads) < target_non_zero:
        best_candidate: Decimal | None = None
        best_gap = Decimal("0")

        for left, right in zip(sorted_loads, sorted_loads[1:]):
            gap = right - left
            if gap < Decimal("2") * e_dec:
                continue
            mid = _quantize_to_e((left + right) / Decimal("2"), e_dec)
            if mid <= left:
                mid = left + e_dec
            if mid >= right:
                mid = right - e_dec
            if left < mid < right and gap > best_gap:
                best_gap = gap
                best_candidate = mid

        if best_candidate is None:
            break
        anchors[best_candidate] = ["Intermediate"]
        sorted_loads = sorted(anchors.keys())

    result: list[ProposedLoadPoint] = []
    if include_zero:
        result.append(ProposedLoadPoint(load_L=Decimal("0"), label="Zero"))
    for lv in sorted_loads:
        result.append(ProposedLoadPoint(load_L=lv, label=" / ".join(anchors[lv])))
    return tuple(result)


def propose_weighing_schedule(
    max_capacity: Decimal | int | str,
    min_capacity: Decimal | int | str,
    e: Decimal | int | str,
    accuracy_class: AccuracyClass | str,
    num_steps: int = 10,
    include_zero: bool = False,
    include_descending: bool = True,
) -> tuple[ScheduledLoadRow, ...]:
    """Build an ascending (and optional descending) weighing schedule from proposed loads."""
    points = propose_test_loads(
        max_capacity=max_capacity,
        min_capacity=min_capacity,
        e=e,
        accuracy_class=accuracy_class,
        num_steps=num_steps,
        include_zero=include_zero,
    )
    rows: list[ScheduledLoadRow] = [
        ScheduledLoadRow(step_order=idx, direction="ASC", load_L=pt.load_L, label=pt.label)
        for idx, pt in enumerate(points, start=1)
    ]
    if include_descending:
        rows.extend(
            ScheduledLoadRow(step_order=idx, direction="DESC", load_L=pt.load_L, label=pt.label)
            for idx, pt in enumerate(reversed(points), start=1)
        )
    return tuple(rows)
