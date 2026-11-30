"""Service layer bridging Django test-sheet models and the pure-Python oiml/ engine."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from django.db import transaction

from apps.core.models import EvaluationMode, VerdictStatus
from apps.instruments.models import Instrument
from apps.reports.models import (
    MANDATORY_REPORT_TEST_CODES,
    TestReport,
    TestVerdict,
    ensure_report_verdicts,
)
from apps.tests.models import (
    DiscriminationTest,
    EccentricityTest,
    RepeatabilityTest,
    TareTest,
    WeighingPerformanceTest,
    ZeroSettingTest,
)
from oiml.errors import ErrorCalculationError, compute_pre_rounding_indication, compute_weighing_error
from oiml.evaluators import (
    DiscriminationCheckInput,
    EccentricityPositionInput,
    EvaluationError,
    RepeatabilityProtocol,
    RepeatabilityReadingInput,
    TareSettingInput,
    Verdict,
    WeighingPointInput,
    ZeroSettingInput,
    evaluate_discrimination,
    evaluate_eccentricity,
    evaluate_repeatability,
    evaluate_zero_setting_and_tare,
    find_missing_weighing_requirements,
)
from oiml.mpe import VerificationStage, mpe


def format_decimal(val: Decimal | None) -> str | None:
    """Format a Decimal without scientific notation or redundant trailing fractional zeros."""
    if val is None:
        return None
    norm = val.normalize()
    if norm == 0:
        return "0"
    text = format(norm, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def get_oiml_stage(report: TestReport) -> VerificationStage:
    if report.evaluation_mode == EvaluationMode.IN_SERVICE:
        return VerificationStage.IN_SERVICE
    return VerificationStage.VERIFICATION


def get_oiml_indication_type(instrument: Instrument) -> str:
    mapping = {
        Instrument.IndicationType.DIGITAL: "digital",
        Instrument.IndicationType.ANALOGUE: "analogue",
        Instrument.IndicationType.NON_SELF: "non_self_indicating",
    }
    return mapping[instrument.indication_type]


def _save_verdict(
    report: TestReport,
    test_code: str,
    status: str,
    max_error: Decimal | None = None,
    applicable_mpe: Decimal | None = None,
    remarks: str = "",
) -> TestVerdict:
    verdict_obj, _ = TestVerdict.objects.update_or_create(
        report=report,
        test_code=test_code,
        defaults={
            "is_applicable": status != VerdictStatus.NA,
            "status": status,
            "max_observed_error": max_error,
            "applicable_mpe": applicable_mpe,
            "remarks": remarks,
        },
    )
    return verdict_obj


def update_overall_report_verdict(report: TestReport) -> str:
    """Recompute TestReport.overall_verdict across all mandatory/applicable TestVerdicts."""
    if not report.is_locked:
        ensure_report_verdicts(report)

    applicable = [
        v
        for v in report.verdicts.all()
        if v.is_applicable and v.status != VerdictStatus.NA
    ]
    if not applicable:
        status = VerdictStatus.INCOMPLETE
    elif any(v.status == VerdictStatus.FAIL for v in applicable):
        status = VerdictStatus.FAIL
    elif any(v.status == VerdictStatus.INCOMPLETE for v in applicable):
        status = VerdictStatus.INCOMPLETE
    else:
        status = VerdictStatus.PASS

    if not report.is_locked and report.overall_verdict != status:
        report.overall_verdict = status
        report.save(update_fields=["overall_verdict", "updated_at"])
    return status


def preview_measurement_rows(
    instrument: Instrument,
    stage: VerificationStage,
    rows_payload: list[dict[str, Any]],
    default_zero_E0: Decimal = Decimal("0"),
) -> dict[str, Any]:
    """Pure calculation preview for weighing, eccentricity, or tare rows using oiml/."""
    computed_rows: list[dict[str, Any]] = []
    any_fail = False
    max_err: Decimal | None = None
    max_mpe: Decimal | None = None

    for idx, row in enumerate(rows_payload):
        load_raw = row.get("load_L")
        ind_raw = row.get("indication_I")
        dl_raw = row.get("delta_L")
        e0_raw = row.get("zero_error_E0", default_zero_E0)

        if load_raw in (None, "") or ind_raw in (None, ""):
            computed_rows.append({"index": idx, "status": "EMPTY"})
            continue

        try:
            res = compute_weighing_error(
                load=str(load_raw),
                indication=str(ind_raw),
                e=instrument.e,
                d=instrument.d,
                accuracy_class=instrument.accuracy_class,
                stage=stage,
                delta_L=str(dl_raw) if dl_raw not in (None, "") else None,
                zero_error_E0=str(e0_raw) if e0_raw not in (None, "") else default_zero_E0,
            )
            if not res.is_pass:
                any_fail = True
            abs_err = abs(res.net_error)
            max_err = abs_err if max_err is None else max(max_err, abs_err)
            max_mpe = res.mpe_limit if max_mpe is None else max(max_mpe, res.mpe_limit)
            computed_rows.append(
                {
                    "index": idx,
                    "status": "PASS" if res.is_pass else "FAIL",
                    "raw_error_E": format_decimal(res.raw_error_E),
                    "pre_rounding_P": format_decimal(res.pre_rounding_P),
                    "corrected_error_Ec": format_decimal(res.corrected_error_Ec),
                    "net_error": format_decimal(res.net_error),
                    "mpe_limit": format_decimal(res.mpe_limit),
                    "is_pass": res.is_pass,
                }
            )
        except (ErrorCalculationError, Exception) as exc:
            computed_rows.append({"index": idx, "status": "ERROR", "error": str(exc)})

    return {
        "rows": computed_rows,
        "summary": {
            "verdict": "FAIL" if any_fail else ("PASS" if max_err is not None else "INCOMPLETE"),
            "max_abs_error": format_decimal(max_err),
            "mpe_used": format_decimal(max_mpe),
        },
    }


@transaction.atomic
def evaluate_and_save_zero_and_tare(
    report: TestReport,
    zero_test: ZeroSettingTest,
    tare_test: TareTest,
    tare_setting_input: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist computed zero-setting, tare-setting, and tare net-weighing verdicts."""
    inst = report.instrument
    stage = get_oiml_stage(report)
    zero_rows = list(zero_test.rows.all())
    tare_rows = list(tare_test.rows.all())

    limit = (
        Decimal("0.5") * inst.d
        if inst.has_auxiliary_device
        else Decimal("0.25") * inst.e
    )

    zero_inputs: list[ZeroSettingInput] = []
    for zr in zero_rows:
        p0 = (
            compute_pre_rounding_indication(zr.indication_I, inst.d, zr.delta_L)
            if zr.delta_L is not None
            else zr.indication_I
        )
        e0 = p0 - zr.preload_L
        zr.zero_error_E0 = e0
        zr.max_allowed_error = limit
        zr.is_pass = abs(e0) <= limit
        zr.save(update_fields=["zero_error_E0", "max_allowed_error", "is_pass"])
        zero_inputs.append(
            ZeroSettingInput(
                preload_L=zr.preload_L,
                indication_I=zr.indication_I,
                delta_L=zr.delta_L if zr.delta_L is not None else Decimal("0"),
            )
        )

    if zero_rows:
        z_pass = all(r.is_pass for r in zero_rows)
        z_status = VerdictStatus.PASS if z_pass else VerdictStatus.FAIL
        max_z_err = max(abs(r.zero_error_E0) for r in zero_rows)
    else:
        z_status = VerdictStatus.INCOMPLETE
        max_z_err = None

    zero_test.verdict = z_status
    zero_test.save(update_fields=["verdict"])
    _save_verdict(report, TestVerdict.TestCode.ZERO_SETTING, z_status, max_z_err, limit)

    # Evaluate Tare setting error if provided
    tare_setting_inputs: list[TareSettingInput] = []
    if tare_setting_input and tare_setting_input.get("tare_load_T"):
        t_load = Decimal(str(tare_setting_input["tare_load_T"]))
        t_ind = Decimal(str(tare_setting_input.get("indication_I") or "0"))
        t_dl_raw = tare_setting_input.get("delta_L")
        pt = (
            compute_pre_rounding_indication(t_ind, inst.d, Decimal(str(t_dl_raw)))
            if t_dl_raw not in (None, "")
            else t_ind
        )
        tare_test.tare_setting_error_ET = pt
        tare_test.tare_setting_limit = limit
        tare_test.tare_setting_pass = abs(pt) <= limit
        tare_setting_inputs.append(
            TareSettingInput(
                tare_load_T=t_load,
                indication_I=t_ind,
                delta_L=Decimal(str(t_dl_raw)) if t_dl_raw not in (None, "") else Decimal("0"),
            )
        )

    # Evaluate Tare net load rows
    tare_row_max_err: Decimal | None = None
    tare_row_max_mpe: Decimal | None = None
    tare_rows_pass = True
    for tr in tare_rows:
        res = compute_weighing_error(
            load=tr.load_L,
            indication=tr.indication_I,
            e=inst.e,
            d=inst.d,
            accuracy_class=inst.accuracy_class,
            stage=stage,
            delta_L=tr.delta_L,
            zero_error_E0=tr.zero_error_E0,
        )
        tr.pre_rounding_P = res.pre_rounding_P
        tr.error_E = res.raw_error_E
        tr.corrected_error_Ec = res.net_error
        tr.mpe_limit = res.mpe_limit
        tr.is_pass = res.is_pass
        tr.save(update_fields=["pre_rounding_P", "error_E", "corrected_error_Ec", "mpe_limit", "is_pass"])
        tare_rows_pass = tare_rows_pass and res.is_pass
        tare_row_max_err = abs(res.net_error) if tare_row_max_err is None else max(tare_row_max_err, abs(res.net_error))
        tare_row_max_mpe = res.mpe_limit if tare_row_max_mpe is None else max(tare_row_max_mpe, res.mpe_limit)

    if not tare_rows and tare_test.tare_setting_pass is None:
        t_status = VerdictStatus.INCOMPLETE
    elif (tare_test.tare_setting_pass is False) or (tare_rows and not tare_rows_pass):
        t_status = VerdictStatus.FAIL
    elif tare_rows and len({r.load_L for r in tare_rows}) < 5:
        t_status = VerdictStatus.INCOMPLETE
    else:
        t_status = VerdictStatus.PASS

    tare_test.verdict = t_status
    tare_test.save()
    _save_verdict(
        report,
        TestVerdict.TestCode.TARE,
        t_status,
        tare_row_max_err or (abs(tare_test.tare_setting_error_ET) if tare_test.tare_setting_error_ET is not None else None),
        tare_row_max_mpe or limit,
    )
    update_overall_report_verdict(report)

    # Also validate combined rule cleanly via oiml evaluator when inputs exist
    if zero_inputs:
        evaluate_zero_setting_and_tare(
            zero_checks=zero_inputs,
            e=inst.e,
            d=inst.d,
            accuracy_class=inst.accuracy_class,
            stage=stage,
            has_auxiliary_device=inst.has_auxiliary_device,
            tare_setting_checks=tare_setting_inputs,
        )
    return {"zero_status": z_status, "tare_status": t_status}


@transaction.atomic
def evaluate_and_save_weighing(report: TestReport, weighing_test: WeighingPerformanceTest) -> WeighingPerformanceTest:
    """Evaluate all WeighingLoadRows using oiml.errors and persist TestVerdict."""
    inst = report.instrument
    stage = get_oiml_stage(report)
    rows = list(weighing_test.rows.all())

    if not rows:
        weighing_test.verdict = VerdictStatus.INCOMPLETE
        weighing_test.save(update_fields=["verdict"])
        _save_verdict(report, TestVerdict.TestCode.WEIGHING, VerdictStatus.INCOMPLETE)
        update_overall_report_verdict(report)
        return weighing_test

    max_err = Decimal("0")
    max_mpe = Decimal("0")
    all_pass = True
    asc_loads: set[Decimal] = set()
    desc_loads: set[Decimal] = set()

    for row in rows:
        res = compute_weighing_error(
            load=row.load_L,
            indication=row.indication_I,
            e=inst.e,
            d=inst.d,
            accuracy_class=inst.accuracy_class,
            stage=stage,
            delta_L=row.delta_L,
            zero_error_E0=weighing_test.initial_zero_E0,
        )
        row.zero_error_E0 = weighing_test.initial_zero_E0
        row.pre_rounding_P = res.pre_rounding_P
        row.error_E = res.raw_error_E
        row.corrected_error_Ec = res.net_error
        row.mpe_limit = res.mpe_limit
        row.is_pass = res.is_pass
        row.save(
            update_fields=[
                "zero_error_E0",
                "pre_rounding_P",
                "error_E",
                "corrected_error_Ec",
                "mpe_limit",
                "is_pass",
            ]
        )
        if row.direction == "ASC":
            asc_loads.add(row.load_L)
        elif row.direction == "DESC":
            desc_loads.add(row.load_L)
        max_err = max(max_err, abs(res.net_error))
        max_mpe = max(max_mpe, res.mpe_limit)
        if not res.is_pass:
            all_pass = False

    min_steps = 10 if report.evaluation_mode == EvaluationMode.TYPE_EVAL else 5
    missing = find_missing_weighing_requirements(
        asc_loads=asc_loads,
        desc_loads=desc_loads,
        min_load_steps=min_steps,
        max_capacity=inst.max_capacity,
        min_capacity=inst.min_capacity,
        unit=inst.unit,
        require_both_directions=True,
    )
    if not all_pass:
        status = VerdictStatus.FAIL
        remarks = " ".join(missing)
    elif missing:
        status = VerdictStatus.INCOMPLETE
        remarks = " ".join(missing)
    else:
        status = VerdictStatus.PASS
        remarks = ""

    weighing_test.verdict = status
    weighing_test.save(update_fields=["verdict"])
    _save_verdict(report, TestVerdict.TestCode.WEIGHING, status, max_err, max_mpe, remarks=remarks)
    update_overall_report_verdict(report)
    return weighing_test


@transaction.atomic
def evaluate_and_save_eccentricity(report: TestReport, ecc_test: EccentricityTest) -> EccentricityTest:
    """Evaluate EccentricityRows using oiml.evaluators.evaluate_eccentricity."""
    inst = report.instrument
    stage = get_oiml_stage(report)
    rows = list(ecc_test.rows.all())

    if not rows:
        ecc_test.verdict = VerdictStatus.INCOMPLETE
        ecc_test.save(update_fields=["verdict"])
        _save_verdict(report, TestVerdict.TestCode.ECCENTRICITY, VerdictStatus.INCOMPLETE)
        update_overall_report_verdict(report)
        return ecc_test

    pos_inputs: list[EccentricityPositionInput] = []
    max_err = Decimal("0")
    max_mpe = Decimal("0")
    all_pass = True

    for row in rows:
        res = compute_weighing_error(
            load=row.load_L,
            indication=row.indication_I,
            e=inst.e,
            d=inst.d,
            accuracy_class=inst.accuracy_class,
            stage=stage,
            delta_L=row.delta_L,
            zero_error_E0=ecc_test.initial_zero_E0,
        )
        row.zero_error_E0 = ecc_test.initial_zero_E0
        row.pre_rounding_P = res.pre_rounding_P
        row.error_E = res.raw_error_E
        row.corrected_error_Ec = res.net_error
        row.mpe_limit = res.mpe_limit
        row.is_pass = res.is_pass
        row.save(
            update_fields=[
                "zero_error_E0",
                "pre_rounding_P",
                "error_E",
                "corrected_error_Ec",
                "mpe_limit",
                "is_pass",
            ]
        )
        max_err = max(max_err, abs(res.net_error))
        max_mpe = max(max_mpe, res.mpe_limit)
        if not res.is_pass:
            all_pass = False
        pos_inputs.append(
            EccentricityPositionInput(
                position_code=row.position_code,
                load_L=row.load_L,
                indication_I=row.indication_I,
                delta_L=row.delta_L,
            )
        )

    remarks = ""
    try:
        eval_res = evaluate_eccentricity(
            positions=pos_inputs,
            max_capacity=inst.max_capacity,
            e=inst.e,
            d=inst.d,
            accuracy_class=inst.accuracy_class,
            support_points=inst.support_points_count,
            stage=stage,
            zero_error_E0=ecc_test.initial_zero_E0,
            max_additive_tare=inst.max_additive_tare or Decimal("0"),
        )
        status = VerdictStatus.PASS if eval_res.verdict == Verdict.PASS else VerdictStatus.FAIL
    except EvaluationError as exc:
        status = VerdictStatus.FAIL if not all_pass else VerdictStatus.INCOMPLETE
        remarks = str(exc)

    ecc_test.verdict = status
    ecc_test.save(update_fields=["verdict"])
    _save_verdict(report, TestVerdict.TestCode.ECCENTRICITY, status, max_err, max_mpe, remarks=remarks)
    update_overall_report_verdict(report)
    return ecc_test


@transaction.atomic
def evaluate_and_save_repeatability(report: TestReport, rep_test: RepeatabilityTest) -> dict[str, Any]:
    """Evaluate RepeatabilityRows per series using oiml.evaluators.evaluate_repeatability."""
    inst = report.instrument
    stage = get_oiml_stage(report)
    protocol = (
        RepeatabilityProtocol.TYPE_EVAL
        if report.evaluation_mode == EvaluationMode.TYPE_EVAL
        else RepeatabilityProtocol.VERIFICATION
    )
    rows = list(rep_test.rows.all())
    if not rows:
        rep_test.verdict = VerdictStatus.INCOMPLETE
        rep_test.save(update_fields=["verdict"])
        _save_verdict(report, TestVerdict.TestCode.REPEATABILITY, VerdictStatus.INCOMPLETE)
        update_overall_report_verdict(report)
        return {"series_summaries": {}, "verdict": VerdictStatus.INCOMPLETE}

    grouped = defaultdict(list)
    for row in rows:
        res = compute_weighing_error(
            load=row.load_L,
            indication=row.indication_I,
            e=inst.e,
            d=inst.d,
            accuracy_class=inst.accuracy_class,
            stage=stage,
            delta_L=row.delta_L,
            zero_error_E0=row.zero_error_E0,
        )
        row.pre_rounding_P = res.pre_rounding_P
        row.error_E = res.raw_error_E
        row.corrected_error_Ec = res.net_error
        row.mpe_limit = res.mpe_limit
        row.is_pass = res.is_pass
        row.save(update_fields=["pre_rounding_P", "error_E", "corrected_error_Ec", "mpe_limit", "is_pass"])
        grouped[row.series_label].append(row)

    series_summaries: dict[str, dict[str, Any]] = {}
    statuses: list[str] = []
    max_spread = Decimal("0")
    max_mpe = Decimal("0")
    remarks_list: list[str] = []

    for label, s_rows in grouped.items():
        inputs = [
            RepeatabilityReadingInput(
                load_L=r.load_L,
                indication_I=r.indication_I,
                delta_L=r.delta_L,
                zero_error_E0=r.zero_error_E0,
            )
            for r in s_rows
        ]
        try:
            eval_res = evaluate_repeatability(
                readings=inputs,
                max_capacity=inst.max_capacity,
                e=inst.e,
                d=inst.d,
                accuracy_class=inst.accuracy_class,
                stage=stage,
                protocol=protocol,
            )
            s_status = VerdictStatus.PASS if eval_res.verdict == Verdict.PASS else VerdictStatus.FAIL
            spread = eval_res.spread
            mpe_used = eval_res.mpe_used
        except EvaluationError as exc:
            p_vals = [r.pre_rounding_P for r in s_rows if r.pre_rounding_P is not None]
            spread = (max(p_vals) - min(p_vals)) if p_vals else Decimal("0")
            mpe_used = mpe(s_rows[0].load_L, inst.e, inst.accuracy_class, stage)
            s_status = VerdictStatus.FAIL if any(r.is_pass is False for r in s_rows) or spread > mpe_used else VerdictStatus.INCOMPLETE
            remarks_list.append(f"{label}: {exc}")

        statuses.append(s_status)
        max_spread = max(max_spread, spread)
        max_mpe = max(max_mpe, mpe_used)
        series_summaries[label] = {
            "count": len(s_rows),
            "spread": spread,
            "mpe_used": mpe_used,
            "status": s_status,
        }

    if VerdictStatus.FAIL in statuses:
        overall = VerdictStatus.FAIL
    elif VerdictStatus.INCOMPLETE in statuses:
        overall = VerdictStatus.INCOMPLETE
    else:
        overall = VerdictStatus.PASS

    rep_test.verdict = overall
    rep_test.save(update_fields=["verdict"])
    _save_verdict(
        report,
        TestVerdict.TestCode.REPEATABILITY,
        overall,
        max_spread,
        max_mpe,
        remarks="; ".join(remarks_list),
    )
    update_overall_report_verdict(report)
    return {"series_summaries": series_summaries, "verdict": overall}


@transaction.atomic
def evaluate_and_save_discrimination(report: TestReport, disc_test: DiscriminationTest) -> DiscriminationTest:
    """Evaluate DiscriminationRows using oiml.evaluators.evaluate_discrimination."""
    inst = report.instrument
    stage = get_oiml_stage(report)
    ind_type = get_oiml_indication_type(inst)
    rows = list(disc_test.rows.all())

    if not rows:
        applicable = report.is_test_applicable(TestVerdict.TestCode.DISCRIMINATION)
        status = VerdictStatus.INCOMPLETE if applicable else VerdictStatus.NA
        remarks = (
            ""
            if applicable
            else "Not applicable for digital instruments unless TYPE_EVAL with d >= 5 mg."
        )
        disc_test.verdict = status
        disc_test.save(update_fields=["verdict"])
        _save_verdict(report, TestVerdict.TestCode.DISCRIMINATION, status, remarks=remarks)
        update_overall_report_verdict(report)
        return disc_test

    inputs = [
        DiscriminationCheckInput(
            base_load_L=r.base_load_L,
            extra_load_added=r.extra_load_added,
            indication_before_I=r.indication_before_I,
            indication_after_I=r.indication_after_I,
            displacement_mm=r.displacement_mm,
            full_mpe_displacement_mm=r.full_mpe_displacement_mm,
        )
        for r in rows
    ]

    remarks = ""
    max_mpe = Decimal("0")
    try:
        eval_res = evaluate_discrimination(
            checks=inputs,
            indication_type=ind_type,
            e=inst.e,
            d=inst.d,
            accuracy_class=inst.accuracy_class,
            stage=stage,
        )
        for row, chk_res in zip(rows, eval_res.check_results):
            row.is_pass = chk_res.is_pass
            row.save(update_fields=["is_pass"])
        status = VerdictStatus.PASS if eval_res.verdict == Verdict.PASS else VerdictStatus.FAIL
        max_mpe = eval_res.mpe_used
    except EvaluationError as exc:
        # Evaluate rows individually when fewer than 3 checks exist yet
        any_fail = False
        for row in rows:
            try:
                single = evaluate_discrimination(
                    checks=[
                        DiscriminationCheckInput(
                            base_load_L=row.base_load_L,
                            extra_load_added=row.extra_load_added,
                            indication_before_I=row.indication_before_I,
                            indication_after_I=row.indication_after_I,
                            displacement_mm=row.displacement_mm,
                            full_mpe_displacement_mm=row.full_mpe_displacement_mm,
                        )
                    ],
                    indication_type=ind_type,
                    e=inst.e,
                    d=inst.d,
                    accuracy_class=inst.accuracy_class,
                    stage=stage,
                    min_checks=1,
                )
                row.is_pass = single.verdict == Verdict.PASS
                row.save(update_fields=["is_pass"])
                max_mpe = max(max_mpe, single.mpe_used)
                if not row.is_pass:
                    any_fail = True
            except EvaluationError:
                pass
        status = VerdictStatus.FAIL if any_fail else VerdictStatus.INCOMPLETE
        remarks = str(exc)

    disc_test.verdict = status
    disc_test.save(update_fields=["verdict"])
    _save_verdict(report, TestVerdict.TestCode.DISCRIMINATION, status, None, max_mpe, remarks=remarks)
    update_overall_report_verdict(report)
    return disc_test
