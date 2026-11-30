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
    SensitivityTest,
    TareTest,
    WeighingPerformanceTest,
    ZeroSettingTest,
)
from oiml.errors import ErrorCalculationError, compute_weighing_error
from oiml.evaluators import (
    DiscriminationCheckInput,
    EccentricityPositionInput,
    EvaluationError,
    RepeatabilityProtocol,
    RepeatabilityReadingInput,
    SensitivityCheckInput,
    TareSettingInput,
    Verdict,
    WeighingPointInput,
    ZeroSettingInput,
    evaluate_discrimination,
    evaluate_eccentricity,
    evaluate_repeatability,
    evaluate_sensitivity,
    evaluate_weighing_performance,
    evaluate_zero_setting_and_tare,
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
    """Persist zero-setting, tare-setting, and tare net-weighing results via oiml.evaluators."""
    inst = report.instrument
    stage = get_oiml_stage(report)
    zero_rows = list(zero_test.rows.all())
    tare_rows = list(tare_test.rows.all())

    zero_inputs = [
        ZeroSettingInput(
            preload_L=zr.preload_L,
            indication_I=zr.indication_I,
            delta_L=zr.delta_L,
        )
        for zr in zero_rows
    ]

    tare_setting_inputs: list[TareSettingInput] = []
    if tare_setting_input and tare_setting_input.get("tare_load_T"):
        t_dl_raw = tare_setting_input.get("delta_L")
        tare_setting_inputs.append(
            TareSettingInput(
                tare_load_T=Decimal(str(tare_setting_input["tare_load_T"])),
                indication_I=Decimal(str(tare_setting_input.get("indication_I") or "0")),
                delta_L=Decimal(str(t_dl_raw)) if t_dl_raw not in (None, "") else None,
            )
        )

    tare_points = [
        WeighingPointInput(
            load_L=tr.load_L,
            indication_I=tr.indication_I,
            direction=tr.direction,
            delta_L=tr.delta_L,
            tare_T=tr.tare_value_T,
            zero_error_E0=tr.zero_error_E0,
        )
        for tr in tare_rows
    ]

    eval_res = evaluate_zero_setting_and_tare(
        zero_checks=zero_inputs,
        e=inst.e,
        d=inst.d,
        accuracy_class=inst.accuracy_class,
        stage=stage,
        is_mechanical_digital=inst.is_mechanical_digital,
        tare_setting_checks=tare_setting_inputs,
        tare_weighing_points=tare_points,
        tare_require_both_directions=False,
        strict=False,
    )

    for zr, z_res in zip(zero_rows, eval_res.zero_results):
        zr.zero_error_E0 = z_res.zero_error_E0
        zr.max_allowed_error = z_res.limit
        zr.is_pass = z_res.is_pass
        zr.save(update_fields=["zero_error_E0", "max_allowed_error", "is_pass"])

    z_status = eval_res.zero_verdict.value
    zero_test.verdict = z_status
    zero_test.save(update_fields=["verdict"])
    _save_verdict(
        report,
        TestVerdict.TestCode.ZERO_SETTING,
        z_status,
        eval_res.max_zero_error,
        eval_res.accuracy_limit,
    )

    if eval_res.tare_setting_results:
        ts_res = eval_res.tare_setting_results[0]
        tare_test.tare_setting_error_ET = ts_res.tare_error_ET
        tare_test.tare_setting_limit = ts_res.limit
        tare_test.tare_setting_pass = ts_res.is_pass
    else:
        tare_test.tare_setting_error_ET = None
        tare_test.tare_setting_limit = None
        tare_test.tare_setting_pass = None

    if eval_res.tare_weighing_result is not None:
        for tr, pt_res in zip(tare_rows, eval_res.tare_weighing_result.point_results):
            err = pt_res.error_result
            tr.pre_rounding_P = err.pre_rounding_P
            tr.error_E = err.raw_error_E
            tr.corrected_error_Ec = err.net_error
            tr.mpe_limit = err.mpe_limit
            tr.is_pass = err.is_pass
            tr.save(update_fields=["pre_rounding_P", "error_E", "corrected_error_Ec", "mpe_limit", "is_pass"])

    t_status = eval_res.tare_verdict.value
    tare_test.verdict = t_status
    tare_test.save()

    tare_err = (
        eval_res.tare_weighing_result.max_abs_error
        if eval_res.tare_weighing_result is not None
        else eval_res.max_tare_setting_error
    )
    tare_mpe = (
        eval_res.tare_weighing_result.mpe_used
        if eval_res.tare_weighing_result is not None
        else eval_res.tare_limit
    )
    _save_verdict(
        report,
        TestVerdict.TestCode.TARE,
        t_status,
        tare_err,
        tare_mpe,
        remarks=" ".join(eval_res.tare_remarks),
    )
    update_overall_report_verdict(report)
    return {"zero_status": z_status, "tare_status": t_status}


@transaction.atomic
def evaluate_and_save_weighing(report: TestReport, weighing_test: WeighingPerformanceTest) -> WeighingPerformanceTest:
    """Evaluate all WeighingLoadRows via oiml.evaluators.evaluate_weighing_performance."""
    inst = report.instrument
    stage = get_oiml_stage(report)
    rows = list(weighing_test.rows.all())

    if not rows:
        weighing_test.verdict = VerdictStatus.INCOMPLETE
        weighing_test.save(update_fields=["verdict"])
        _save_verdict(
            report,
            TestVerdict.TestCode.WEIGHING,
            VerdictStatus.INCOMPLETE,
            remarks="No weighing load rows recorded.",
        )
        update_overall_report_verdict(report)
        return weighing_test

    min_steps = 10 if report.evaluation_mode == EvaluationMode.TYPE_EVAL else 5
    points = [
        WeighingPointInput(
            load_L=row.load_L,
            indication_I=row.indication_I,
            direction=row.direction,
            delta_L=row.delta_L,
        )
        for row in rows
    ]
    eval_res = evaluate_weighing_performance(
        points=points,
        e=inst.e,
        d=inst.d,
        accuracy_class=inst.accuracy_class,
        stage=stage,
        zero_error_E0=weighing_test.initial_zero_E0,
        min_load_steps=min_steps,
        require_both_directions=True,
        max_capacity=inst.max_capacity,
        min_capacity=inst.min_capacity,
        unit=inst.unit,
        strict=False,
    )

    for row, pt_res in zip(rows, eval_res.point_results):
        err = pt_res.error_result
        row.zero_error_E0 = weighing_test.initial_zero_E0
        row.pre_rounding_P = err.pre_rounding_P
        row.error_E = err.raw_error_E
        row.corrected_error_Ec = err.net_error
        row.mpe_limit = err.mpe_limit
        row.is_pass = err.is_pass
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

    status = eval_res.verdict.value
    weighing_test.verdict = status
    weighing_test.save(update_fields=["verdict"])
    _save_verdict(
        report,
        TestVerdict.TestCode.WEIGHING,
        status,
        eval_res.max_abs_error,
        eval_res.mpe_used,
        remarks=" ".join(eval_res.remarks),
    )
    update_overall_report_verdict(report)
    return weighing_test


@transaction.atomic
def evaluate_and_save_eccentricity(report: TestReport, ecc_test: EccentricityTest) -> EccentricityTest:
    """Evaluate EccentricityRows via oiml.evaluators.evaluate_eccentricity."""
    inst = report.instrument
    stage = get_oiml_stage(report)
    rows = list(ecc_test.rows.all())

    if not rows:
        ecc_test.verdict = VerdictStatus.INCOMPLETE
        ecc_test.save(update_fields=["verdict"])
        _save_verdict(report, TestVerdict.TestCode.ECCENTRICITY, VerdictStatus.INCOMPLETE)
        update_overall_report_verdict(report)
        return ecc_test

    pos_inputs = [
        EccentricityPositionInput(
            position_code=row.position_code,
            load_L=row.load_L,
            indication_I=row.indication_I,
            delta_L=row.delta_L,
        )
        for row in rows
    ]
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
        strict=False,
    )

    for row, pos_res in zip(rows, eval_res.position_results):
        err = pos_res.error_result
        row.zero_error_E0 = ecc_test.initial_zero_E0
        row.pre_rounding_P = err.pre_rounding_P
        row.error_E = err.raw_error_E
        row.corrected_error_Ec = err.net_error
        row.mpe_limit = err.mpe_limit
        row.is_pass = err.is_pass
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

    status = eval_res.verdict.value
    ecc_test.verdict = status
    ecc_test.save(update_fields=["verdict"])
    _save_verdict(
        report,
        TestVerdict.TestCode.ECCENTRICITY,
        status,
        eval_res.max_abs_error,
        eval_res.mpe_used,
        remarks=" ".join(eval_res.remarks),
    )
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


@transaction.atomic
def evaluate_and_save_sensitivity(report: TestReport, sens_test: SensitivityTest) -> SensitivityTest:
    """Evaluate SensitivityRows via oiml.evaluators.evaluate_sensitivity (Clause 6.1, A.4.9)."""
    inst = report.instrument
    stage = get_oiml_stage(report)
    rows = list(sens_test.rows.all())
    applicable = report.is_test_applicable(TestVerdict.TestCode.SENSITIVITY)

    if not rows:
        status = VerdictStatus.INCOMPLETE if applicable else VerdictStatus.NA
        remark = (
            ""
            if applicable
            else "Not applicable; applies only to non-self-indicating instruments (Clause 6.1 / A.4.9)."
        )
        sens_test.verdict = status
        sens_test.save(update_fields=["verdict"])
        _save_verdict(report, TestVerdict.TestCode.SENSITIVITY, status, remarks=remark)
        update_overall_report_verdict(report)
        return sens_test

    inputs = [
        SensitivityCheckInput(
            base_load_L=r.base_load_L,
            extra_load_added=r.extra_load_mpe,
            midpoint_before_mm=r.midpoint_before_mm,
            midpoint_after_mm=r.midpoint_after_mm,
            min_required_displacement_mm=r.min_required_mm,
        )
        for r in rows
    ]
    eval_res = evaluate_sensitivity(
        checks=inputs,
        e=inst.e,
        accuracy_class=inst.accuracy_class,
        stage=stage,
        strict=False,
    )

    for row, chk_res in zip(rows, eval_res.check_results):
        row.displacement_mm = chk_res.displacement_mm
        row.is_pass = chk_res.is_pass
        row.save(update_fields=["displacement_mm", "is_pass"])

    status = eval_res.verdict.value
    sens_test.verdict = status
    sens_test.save(update_fields=["verdict"])
    _save_verdict(
        report,
        TestVerdict.TestCode.SENSITIVITY,
        status,
        None,
        eval_res.mpe_used,
        remarks=" ".join(eval_res.remarks),
    )
    update_overall_report_verdict(report)
    return sens_test
