"""Unit tests for pure-Python OIML R 76-1 test load point proposal."""

from __future__ import annotations

from decimal import Decimal

import pytest

from oiml.loads import LoadProposalError, propose_test_loads, propose_weighing_schedule
from oiml.parameters import AccuracyClass


class TestProposeTestLoads:
    @pytest.mark.parametrize(
        ("acc_class", "min_cap", "max_cap", "e", "expected_anchors"),
        [
            (
                AccuracyClass.I,
                Decimal("0.1"),
                Decimal("220"),
                Decimal("0.001"),
                [Decimal("0.1"), Decimal("50"), Decimal("110"), Decimal("200"), Decimal("220")],
            ),
            (
                AccuracyClass.II,
                Decimal("5"),
                Decimal("3200"),
                Decimal("0.1"),
                [Decimal("5"), Decimal("500"), Decimal("1600"), Decimal("2000"), Decimal("3200")],
            ),
            (
                AccuracyClass.III,
                Decimal("1"),
                Decimal("150"),
                Decimal("0.05"),
                [Decimal("1"), Decimal("25"), Decimal("75"), Decimal("100"), Decimal("150")],
            ),
            (
                AccuracyClass.IIII,
                Decimal("5"),
                Decimal("500"),
                Decimal("0.5"),
                [Decimal("5"), Decimal("25"), Decimal("100"), Decimal("250"), Decimal("500")],
            ),
        ],
    )
    def test_includes_min_changeovers_half_max_and_max_for_all_classes(
        self,
        acc_class: AccuracyClass,
        min_cap: Decimal,
        max_cap: Decimal,
        e: Decimal,
        expected_anchors: list[Decimal],
    ):
        pts = propose_test_loads(max_cap, min_cap, e, acc_class, num_steps=10)
        loads = [p.load_L for p in pts]

        assert len(loads) == 10
        assert loads == sorted(loads)
        assert len(set(loads)) == 10
        for anchor in expected_anchors:
            assert anchor in loads

        # All intermediate & 1/2 Max loads align cleanly to multiples of e
        for lv in loads:
            assert lv % e == 0

    def test_deduplicates_when_half_max_equals_changeover(self):
        # Class III, Max = 50 kg, e = 0.05 kg -> 500e = 25 kg == 1/2 Max; 2000e = 100 kg > Max
        pts = propose_test_loads(Decimal("50"), Decimal("1"), Decimal("0.05"), "III", num_steps=10)
        loads = [p.load_L for p in pts]
        assert len(loads) == 10
        assert len(set(loads)) == 10
        point_25 = next(p for p in pts if p.load_L == Decimal("25"))
        assert "500e" in point_25.label
        assert "1/2 Max" in point_25.label

    def test_include_zero_and_custom_step_count(self):
        pts = propose_test_loads(Decimal("150"), Decimal("1"), Decimal("0.05"), "III", num_steps=6, include_zero=True)
        assert len(pts) == 6
        assert pts[0].load_L == Decimal("0")
        assert pts[1].load_L == Decimal("1")
        assert pts[-1].load_L == Decimal("150")

    def test_propose_weighing_schedule_asc_and_desc(self):
        sched = propose_weighing_schedule(Decimal("150"), Decimal("1"), Decimal("0.05"), "III", num_steps=10)
        assert len(sched) == 20
        asc = [r for r in sched if r.direction == "ASC"]
        desc = [r for r in sched if r.direction == "DESC"]
        assert len(asc) == 10
        assert len(desc) == 10
        assert [r.load_L for r in asc] == list(reversed([r.load_L for r in desc]))
        assert [r.step_order for r in asc] == list(range(1, 11))
        assert [r.step_order for r in desc] == list(range(1, 11))

    def test_invalid_inputs_raise_error(self):
        with pytest.raises(LoadProposalError):
            propose_test_loads(Decimal("1"), Decimal("5"), Decimal("0.1"), "III")
        with pytest.raises(LoadProposalError):
            propose_test_loads(Decimal("100"), Decimal("1"), Decimal("0"), "III")
        with pytest.raises(LoadProposalError):
            propose_test_loads(Decimal("100"), Decimal("1"), Decimal("0.1"), "III", num_steps=1)
        with pytest.raises(LoadProposalError):
            propose_test_loads(100.0, Decimal("1"), Decimal("0.1"), "III")  # type: ignore[arg-type]
