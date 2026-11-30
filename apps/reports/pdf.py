"""Canonical approval snapshot, SHA-256 sealing, and OIML R 76-2 A4 PDF generator."""

from __future__ import annotations

import hashlib
import io
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from xml.sax.saxutils import escape

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.core.models import VerdictStatus
from apps.reports.models import TestReport


def _fmt_dec(val: Decimal | None) -> str | None:
    if val is None:
        return None
    norm = val.normalize()
    if norm == 0:
        return "0"
    text = format(norm, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _fmt_dt(val: datetime | date | None) -> str | None:
    if val is None:
        return None
    return val.isoformat()


def _fmt_bool_verdict(val: bool | None) -> str | None:
    if val is None:
        return None
    return "PASS" if val else "FAIL"


def _conformity_statement(overall_verdict: str) -> str:
    if overall_verdict == VerdictStatus.PASS:
        return (
            "CONFORMING — Based on the recorded metrological test results, the non-automatic "
            "weighing instrument complies with the applicable requirements of OIML R 76-1 (2006)."
        )
    if overall_verdict == VerdictStatus.FAIL:
        return (
            "NOT CONFORMING — One or more applicable test results exceed the Maximum Permissible "
            "Errors or fail the requirements of OIML R 76-1 (2006)."
        )
    return "INCOMPLETE — Applicable mandatory tests are not yet complete."


def _serialize_zero_setting(report: TestReport) -> dict[str, Any] | None:
    zt = getattr(report, "zero_setting_test", None)
    if zt is None:
        return None
    return {
        "device_type": zt.zero_device_type,
        "device_type_display": zt.get_zero_device_type_display(),
        "verdict": zt.verdict,
        "rows": [
            {
                "check_type": r.check_type,
                "check_type_display": r.get_check_type_display(),
                "preload_L": _fmt_dec(r.preload_L),
                "indication_I": _fmt_dec(r.indication_I),
                "delta_L": _fmt_dec(r.delta_L),
                "zero_error_E0": _fmt_dec(r.zero_error_E0),
                "max_allowed_error": _fmt_dec(r.max_allowed_error),
                "is_pass": r.is_pass,
            }
            for r in zt.rows.all().order_by("id")
        ],
    }


def _serialize_tare(report: TestReport) -> dict[str, Any] | None:
    tt = getattr(report, "tare_test", None)
    if tt is None:
        return None
    return {
        "device_type": tt.tare_device_type,
        "device_type_display": tt.get_tare_device_type_display(),
        "tare_setting_error_ET": _fmt_dec(tt.tare_setting_error_ET),
        "tare_setting_limit": _fmt_dec(tt.tare_setting_limit),
        "tare_setting_pass": tt.tare_setting_pass,
        "verdict": tt.verdict,
        "rows": [
            {
                "tare_value_T": _fmt_dec(r.tare_value_T),
                "direction": r.direction,
                "step_order": r.step_order,
                "load_L": _fmt_dec(r.load_L),
                "indication_I": _fmt_dec(r.indication_I),
                "delta_L": _fmt_dec(r.delta_L),
                "pre_rounding_P": _fmt_dec(r.pre_rounding_P),
                "error_E": _fmt_dec(r.error_E),
                "corrected_error_Ec": _fmt_dec(r.corrected_error_Ec),
                "mpe_limit": _fmt_dec(r.mpe_limit),
                "is_pass": r.is_pass,
            }
            for r in tt.rows.all().order_by("tare_value_T", "direction", "step_order")
        ],
    }


def _serialize_weighing(report: TestReport) -> dict[str, Any] | None:
    wt = getattr(report, "weighing_test", None)
    if wt is None:
        return None
    return {
        "ambient_temp_c": _fmt_dec(wt.ambient_temp_c),
        "initial_zero_E0": _fmt_dec(wt.initial_zero_E0),
        "notes": wt.notes,
        "verdict": wt.verdict,
        "rows": [
            {
                "step_order": r.step_order,
                "direction": r.direction,
                "load_L": _fmt_dec(r.load_L),
                "indication_I": _fmt_dec(r.indication_I),
                "delta_L": _fmt_dec(r.delta_L),
                "zero_error_E0": _fmt_dec(r.zero_error_E0),
                "pre_rounding_P": _fmt_dec(r.pre_rounding_P),
                "error_E": _fmt_dec(r.error_E),
                "corrected_error_Ec": _fmt_dec(r.corrected_error_Ec),
                "mpe_limit": _fmt_dec(r.mpe_limit),
                "is_pass": r.is_pass,
            }
            for r in wt.rows.all().order_by("direction", "step_order")
        ],
    }


def _serialize_eccentricity(report: TestReport) -> dict[str, Any] | None:
    et = getattr(report, "eccentricity_test", None)
    if et is None:
        return None
    return {
        "test_load_L": _fmt_dec(et.test_load_L),
        "initial_zero_E0": _fmt_dec(et.initial_zero_E0),
        "receptor_geometry": et.receptor_geometry,
        "verdict": et.verdict,
        "rows": [
            {
                "position_code": r.position_code,
                "position_label": r.position_label,
                "load_L": _fmt_dec(r.load_L),
                "indication_I": _fmt_dec(r.indication_I),
                "delta_L": _fmt_dec(r.delta_L),
                "zero_error_E0": _fmt_dec(r.zero_error_E0),
                "pre_rounding_P": _fmt_dec(r.pre_rounding_P),
                "error_E": _fmt_dec(r.error_E),
                "corrected_error_Ec": _fmt_dec(r.corrected_error_Ec),
                "mpe_limit": _fmt_dec(r.mpe_limit),
                "is_pass": r.is_pass,
            }
            for r in et.rows.all().order_by("position_code")
        ],
    }


def _serialize_repeatability(report: TestReport) -> dict[str, Any] | None:
    rt = getattr(report, "repeatability_test", None)
    if rt is None:
        return None
    return {
        "verdict": rt.verdict,
        "rows": [
            {
                "series_label": r.series_label,
                "run_number": r.run_number,
                "load_L": _fmt_dec(r.load_L),
                "indication_I": _fmt_dec(r.indication_I),
                "delta_L": _fmt_dec(r.delta_L),
                "zero_error_E0": _fmt_dec(r.zero_error_E0),
                "pre_rounding_P": _fmt_dec(r.pre_rounding_P),
                "error_E": _fmt_dec(r.error_E),
                "corrected_error_Ec": _fmt_dec(r.corrected_error_Ec),
                "mpe_limit": _fmt_dec(r.mpe_limit),
                "is_pass": r.is_pass,
            }
            for r in rt.rows.all().order_by("series_label", "run_number")
        ],
    }


def _serialize_discrimination(report: TestReport) -> dict[str, Any] | None:
    dt = getattr(report, "discrimination_test", None)
    if dt is None:
        return None
    return {
        "verdict": dt.verdict,
        "rows": [
            {
                "base_load_L": _fmt_dec(r.base_load_L),
                "extra_load_added": _fmt_dec(r.extra_load_added),
                "indication_before_I": _fmt_dec(r.indication_before_I),
                "indication_after_I": _fmt_dec(r.indication_after_I),
                "displacement_mm": _fmt_dec(r.displacement_mm),
                "full_mpe_displacement_mm": _fmt_dec(r.full_mpe_displacement_mm),
                "is_pass": r.is_pass,
            }
            for r in dt.rows.all().order_by("base_load_L", "id")
        ],
    }


def _serialize_sensitivity(report: TestReport) -> dict[str, Any] | None:
    st = getattr(report, "sensitivity_test", None)
    if st is None:
        return None
    return {
        "verdict": st.verdict,
        "rows": [
            {
                "base_load_L": _fmt_dec(r.base_load_L),
                "extra_load_mpe": _fmt_dec(r.extra_load_mpe),
                "midpoint_before_mm": _fmt_dec(r.midpoint_before_mm),
                "midpoint_after_mm": _fmt_dec(r.midpoint_after_mm),
                "displacement_mm": _fmt_dec(r.displacement_mm),
                "min_required_mm": _fmt_dec(r.min_required_mm),
                "is_pass": r.is_pass,
            }
            for r in st.rows.all().order_by("base_load_L", "id")
        ],
    }


def build_approved_snapshot(
    report: TestReport,
    *,
    reviewer,
    approved_at: datetime,
) -> dict[str, Any]:
    """Build a JSON-serializable immutable snapshot of the entire OIML R 76-2 report."""
    inst = report.instrument
    tester = report.tester

    return {
        "schema_version": "1.0",
        "standard": "OIML R 76-1 (2006) / OIML R 76-2 (2007)",
        "header": {
            "report_no": report.report_no,
            "revision": report.revision,
            "evaluation_mode": report.evaluation_mode,
            "evaluation_mode_display": report.get_evaluation_mode_display(),
            "status": TestReport.WorkflowStatus.APPROVED,
            "test_start_date": _fmt_dt(report.test_start_date),
            "test_end_date": _fmt_dt(report.test_end_date),
            "test_location": report.test_location,
            "ambient_temp_start_c": _fmt_dec(report.ambient_temp_start_c),
            "ambient_temp_end_c": _fmt_dec(report.ambient_temp_end_c),
            "rel_humidity_start_pct": _fmt_dec(report.rel_humidity_start_pct),
            "rel_humidity_end_pct": _fmt_dec(report.rel_humidity_end_pct),
            "pressure_hpa": _fmt_dec(report.pressure_hpa),
            "submitted_at": _fmt_dt(report.submitted_at),
            "approved_at": _fmt_dt(approved_at),
            "review_comments": report.review_comments,
        },
        "organization": {
            "name": report.organization.name,
            "code": report.organization.code,
            "address": report.organization.address,
            "country": report.organization.country,
            "accreditation_no": report.organization.accreditation_no,
        },
        "applicant": {
            "name": report.applicant.name,
            "address": report.applicant.address,
            "contact_person": report.applicant.contact_person,
            "email": report.applicant.email,
            "phone": report.applicant.phone,
        },
        "manufacturer": (
            {
                "name": report.manufacturer.name,
                "address": report.manufacturer.address,
            }
            if report.manufacturer
            else None
        ),
        "personnel": {
            "tester_username": tester.username,
            "tester_name": tester.get_full_name() or tester.username,
            "reviewer_username": reviewer.username,
            "reviewer_name": reviewer.get_full_name() or reviewer.username,
            "test_start_date": _fmt_dt(report.test_start_date),
            "test_end_date": _fmt_dt(report.test_end_date),
            "submitted_at": _fmt_dt(report.submitted_at),
            "approved_at": _fmt_dt(approved_at),
        },
        "instrument": {
            "make": inst.make,
            "model_name": inst.model_name,
            "serial_no": inst.serial_no,
            "type_approval_no": inst.type_approval_no,
            "accuracy_class": inst.accuracy_class,
            "indication_type": inst.indication_type,
            "indication_type_display": inst.get_indication_type_display(),
            "range_mode": inst.range_mode,
            "range_mode_display": inst.get_range_mode_display(),
            "has_auxiliary_device": inst.has_auxiliary_device,
            "is_grading_instrument": inst.is_grading_instrument,
            "is_mechanical_digital": inst.is_mechanical_digital,
            "unit": inst.unit,
            "max_capacity": _fmt_dec(inst.max_capacity),
            "min_capacity": _fmt_dec(inst.min_capacity),
            "d": _fmt_dec(inst.d),
            "e": _fmt_dec(inst.e),
            "n": inst.n,
            "max_subtractive_tare": _fmt_dec(inst.max_subtractive_tare),
            "max_additive_tare": _fmt_dec(inst.max_additive_tare),
            "temp_min_c": _fmt_dec(inst.temp_min_c),
            "temp_max_c": _fmt_dec(inst.temp_max_c),
            "nominal_voltage_v": _fmt_dec(inst.nominal_voltage_v),
            "power_type": inst.power_type,
            "support_points_count": inst.support_points_count,
            "declared_warmup_min": inst.declared_warmup_min,
            "ranges": [
                {
                    "range_index": rg.range_index,
                    "min_capacity": _fmt_dec(rg.min_capacity),
                    "max_capacity": _fmt_dec(rg.max_capacity),
                    "d": _fmt_dec(rg.d),
                    "e": _fmt_dec(rg.e),
                    "n": rg.n,
                }
                for rg in inst.ranges.all().order_by("range_index")
            ],
        },
        "reference_standards": [
            {
                "identifier": link.reference_standard.identifier,
                "description": link.reference_standard.description,
                "weight_class": link.reference_standard.weight_class,
                "nominal_range_desc": link.reference_standard.nominal_range_desc,
                "certificate_no_snapshot": link.certificate_no_snapshot,
                "expiry_date_snapshot": _fmt_dt(link.expiry_date_snapshot),
                "calibrated_by": link.reference_standard.calibrated_by,
            }
            for link in report.standard_links.select_related("reference_standard").order_by(
                "reference_standard__identifier"
            )
        ],
        "verdicts": [
            {
                "test_code": v.test_code,
                "test_name": v.get_test_code_display(),
                "is_applicable": v.is_applicable,
                "status": v.status,
                "max_observed_error": _fmt_dec(v.max_observed_error),
                "applicable_mpe": _fmt_dec(v.applicable_mpe),
                "remarks": v.remarks,
            }
            for v in report.verdicts.all().order_by("test_code")
        ],
        "overall_verdict": report.overall_verdict,
        "conformity_statement": _conformity_statement(report.overall_verdict),
        "tests": {
            "zero_setting": _serialize_zero_setting(report),
            "tare": _serialize_tare(report),
            "weighing": _serialize_weighing(report),
            "eccentricity": _serialize_eccentricity(report),
            "repeatability": _serialize_repeatability(report),
            "discrimination": _serialize_discrimination(report),
            "sensitivity": _serialize_sensitivity(report),
        },
    }


def canonical_json_bytes(snapshot: dict[str, Any]) -> bytes:
    """Encode snapshot deterministically for cryptographic hashing."""
    return json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def compute_snapshot_sha256(snapshot: dict[str, Any]) -> str:
    """Compute SHA-256 hex digest over canonical snapshot JSON."""
    return hashlib.sha256(canonical_json_bytes(snapshot)).hexdigest()


def render_report_pdf(snapshot: dict[str, Any], *, sha256_digest: str) -> bytes:
    """Render an A4 PDF following OIML R 76-2 test report structure using ReportLab."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=16 * mm,
        bottomMargin=18 * mm,
        title=f"OIML R 76-2 Report {snapshot['header']['report_no']}",
        author=snapshot["organization"]["name"],
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Heading1"],
        fontSize=14,
        leading=17,
        spaceAfter=4,
        textColor=colors.HexColor("#112233"),
    )
    h2_style = ParagraphStyle(
        "SectionHeading",
        parent=styles["Heading2"],
        fontSize=10.5,
        leading=13,
        spaceBefore=8,
        spaceAfter=4,
        textColor=colors.HexColor("#1b365d"),
    )
    body_style = ParagraphStyle(
        "BodySmall",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=11,
    )
    cell_style = ParagraphStyle(
        "CellSmall",
        parent=styles["Normal"],
        fontSize=7.5,
        leading=9.5,
    )

    def p(text: Any, style=cell_style) -> Paragraph:
        return Paragraph(escape(str(text if text not in (None, "") else "-")), style)

    def _styled_table(data: list[list[Any]], col_widths: list[float]) -> Table:
        tbl = Table(data, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1b365d")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, 0), 7.5),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f7fa")]),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cfd6de")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        return tbl

    hdr = snapshot["header"]
    org = snapshot["organization"]
    app = snapshot["applicant"]
    pers = snapshot["personnel"]
    inst = snapshot["instrument"]
    unit = inst["unit"]
    usable_w = A4[0] - 28 * mm

    story: list[Any] = []
    story.append(p(org["name"], styles["Heading3"]))
    story.append(
        p(
            f"{org['address']}, {org['country']}"
            + (f" | Accreditation: {org['accreditation_no']}" if org.get("accreditation_no") else ""),
            body_style,
        )
    )
    story.append(Spacer(1, 3 * mm))
    story.append(p("OIML R 76-2 TEST REPORT — NON-AUTOMATIC WEIGHING INSTRUMENT", title_style))
    story.append(
        p(
            f"Report No: {hdr['report_no']} (Rev {hdr['revision']}) | "
            f"Mode: {hdr['evaluation_mode_display']} | Overall Verdict: {snapshot['overall_verdict']}",
            body_style,
        )
    )
    story.append(Spacer(1, 2 * mm))
    story.append(p(snapshot["conformity_statement"], body_style))

    # 1. General Information & Personnel
    story.append(p("1. General Information & Environmental Conditions", h2_style))
    meta_rows = [
        [p("Field"), p("Details"), p("Field"), p("Details")],
        [p("Applicant"), p(f"{app['name']} ({app['address']})"), p("Test Location"), p(hdr["test_location"])],
        [
            p("Test Dates"),
            p(f"{hdr['test_start_date']} to {hdr.get('test_end_date') or '-'}"),
            p("Environment"),
            p(
                f"Temp: {hdr.get('ambient_temp_start_c') or '-'} .. {hdr.get('ambient_temp_end_c') or '-'} °C; "
                f"RH: {hdr.get('rel_humidity_start_pct') or '-'} .. {hdr.get('rel_humidity_end_pct') or '-'} %; "
                f"P: {hdr.get('pressure_hpa') or '-'} hPa"
            ),
        ],
        [
            p("Tested By"),
            p(f"{pers['tester_name']} ({pers['tester_username']})"),
            p("Approved By"),
            p(f"{pers['reviewer_name']} on {hdr['approved_at']}"),
        ],
    ]
    story.append(_styled_table(meta_rows, [26 * mm, usable_w / 2 - 26 * mm, 26 * mm, usable_w / 2 - 26 * mm]))

    # 2. Instrument Identification
    story.append(p("2. Instrument Identification & Metrological Parameters", h2_style))
    inst_rows = [
        [p("Parameter"), p("Value"), p("Parameter"), p("Value")],
        [p("Make / Model"), p(f"{inst['make']} {inst['model_name']}"), p("Serial No."), p(inst["serial_no"])],
        [
            p("Accuracy Class"),
            p(f"Class {inst['accuracy_class']} ({inst['indication_type_display']})"),
            p("Range Mode"),
            p(inst["range_mode_display"]),
        ],
        [
            p("Min / Max"),
            p(f"{inst['min_capacity']} {unit} / {inst['max_capacity']} {unit}"),
            p("e / d / n"),
            p(f"{inst['e']} {unit} / {inst['d']} {unit} / {inst['n']}"),
        ],
    ]
    story.append(_styled_table(inst_rows, [28 * mm, usable_w / 2 - 28 * mm, 28 * mm, usable_w / 2 - 28 * mm]))

    # 3. Reference Standards
    story.append(p("3. Reference Standards Used", h2_style))
    std_rows = [[p("Identifier"), p("Description"), p("Class"), p("Certificate No."), p("Expiry")]]
    for std in snapshot["reference_standards"]:
        std_rows.append(
            [
                p(std["identifier"]),
                p(f"{std['description']} ({std['nominal_range_desc']})"),
                p(std["weight_class"]),
                p(std["certificate_no_snapshot"]),
                p(std["expiry_date_snapshot"]),
            ]
        )
    if len(std_rows) == 1:
        std_rows.append([p("-"), p("No reference standards linked"), p("-"), p("-"), p("-")])
    story.append(_styled_table(std_rows, [25 * mm, 66 * mm, 16 * mm, 45 * mm, usable_w - 152 * mm]))

    # 4. Summary of Verdicts
    story.append(p("4. Summary of OIML R 76-2 Test Verdicts", h2_style))
    v_rows = [[p("Test Module"), p("Verdict"), p("Max Error/Spread"), p("Applicable MPE"), p("Remarks")]]
    for v in snapshot["verdicts"]:
        v_rows.append(
            [
                p(v["test_name"]),
                p(v["status"]),
                p(v.get("max_observed_error")),
                p(v.get("applicable_mpe")),
                p(v.get("remarks")),
            ]
        )
    story.append(_styled_table(v_rows, [56 * mm, 22 * mm, 28 * mm, 28 * mm, usable_w - 134 * mm]))

    # 5. Detailed Test Results
    tests = snapshot["tests"]

    if tests["zero_setting"]:
        story.append(p(f"5.1 Zero-Setting Test ({tests['zero_setting']['verdict']})", h2_style))
        rows = [[p("Type"), p(f"Preload ({unit})"), p(f"I ({unit})"), p("ΔL"), p("E0"), p("Limit"), p("Result")]]
        for r in tests["zero_setting"]["rows"]:
            rows.append(
                [
                    p(r["check_type_display"]),
                    p(r["preload_L"]),
                    p(r["indication_I"]),
                    p(r.get("delta_L")),
                    p(r.get("zero_error_E0")),
                    p(r.get("max_allowed_error")),
                    p(_fmt_bool_verdict(r.get("is_pass"))),
                ]
            )
        story.append(_styled_table(rows, [38 * mm, 22 * mm, 22 * mm, 20 * mm, 24 * mm, 24 * mm, usable_w - 150 * mm]))

    if tests["tare"] and tests["tare"]["rows"]:
        story.append(p(f"5.2 Tare Test ({tests['tare']['verdict']})", h2_style))
        rows = [[p("T"), p("Dir"), p(f"L_net ({unit})"), p("I"), p("E"), p("Ec"), p("MPE"), p("Result")]]
        for r in tests["tare"]["rows"]:
            rows.append(
                [
                    p(r["tare_value_T"]),
                    p(r["direction"]),
                    p(r["load_L"]),
                    p(r["indication_I"]),
                    p(r.get("error_E")),
                    p(r.get("corrected_error_Ec")),
                    p(r.get("mpe_limit")),
                    p(_fmt_bool_verdict(r.get("is_pass"))),
                ]
            )
        story.append(_styled_table(rows, [20 * mm, 14 * mm, 24 * mm, 24 * mm, 24 * mm, 24 * mm, 24 * mm, usable_w - 154 * mm]))

    if tests["weighing"] and tests["weighing"]["rows"]:
        story.append(p(f"5.3 Weighing Performance Test ({tests['weighing']['verdict']})", h2_style))
        rows = [[p("#"), p("Dir"), p(f"L ({unit})"), p(f"I ({unit})"), p("ΔL"), p("E"), p("Ec"), p("MPE"), p("Result")]]
        for r in tests["weighing"]["rows"]:
            rows.append(
                [
                    p(r["step_order"]),
                    p(r["direction"]),
                    p(r["load_L"]),
                    p(r["indication_I"]),
                    p(r.get("delta_L")),
                    p(r.get("error_E")),
                    p(r.get("corrected_error_Ec")),
                    p(r.get("mpe_limit")),
                    p(_fmt_bool_verdict(r.get("is_pass"))),
                ]
            )
        story.append(_styled_table(rows, [11 * mm, 13 * mm, 24 * mm, 24 * mm, 19 * mm, 22 * mm, 22 * mm, 22 * mm, usable_w - 157 * mm]))

    if tests["eccentricity"] and tests["eccentricity"]["rows"]:
        story.append(p(f"5.4 Eccentricity Test ({tests['eccentricity']['verdict']})", h2_style))
        rows = [[p("Position"), p(f"L ({unit})"), p(f"I ({unit})"), p("E"), p("Ec"), p("MPE"), p("Result")]]
        for r in tests["eccentricity"]["rows"]:
            rows.append(
                [
                    p(f"{r['position_code']} ({r['position_label']})"),
                    p(r["load_L"]),
                    p(r["indication_I"]),
                    p(r.get("error_E")),
                    p(r.get("corrected_error_Ec")),
                    p(r.get("mpe_limit")),
                    p(_fmt_bool_verdict(r.get("is_pass"))),
                ]
            )
        story.append(_styled_table(rows, [42 * mm, 24 * mm, 24 * mm, 22 * mm, 22 * mm, 22 * mm, usable_w - 156 * mm]))

    if tests["repeatability"] and tests["repeatability"]["rows"]:
        story.append(p(f"5.5 Repeatability Test ({tests['repeatability']['verdict']})", h2_style))
        rows = [[p("Series"), p("Run"), p(f"L ({unit})"), p(f"I ({unit})"), p("P"), p("E"), p("MPE"), p("Result")]]
        for r in tests["repeatability"]["rows"]:
            rows.append(
                [
                    p(r["series_label"]),
                    p(r["run_number"]),
                    p(r["load_L"]),
                    p(r["indication_I"]),
                    p(r.get("pre_rounding_P")),
                    p(r.get("error_E")),
                    p(r.get("mpe_limit")),
                    p(_fmt_bool_verdict(r.get("is_pass"))),
                ]
            )
        story.append(_styled_table(rows, [32 * mm, 13 * mm, 22 * mm, 22 * mm, 24 * mm, 22 * mm, 22 * mm, usable_w - 157 * mm]))

    if tests["discrimination"] and tests["discrimination"]["rows"]:
        story.append(p(f"5.6 Discrimination Test ({tests['discrimination']['verdict']})", h2_style))
        rows = [[p(f"Base Load ({unit})"), p("Extra Load"), p("I_before"), p("I_after"), p("Disp (mm)"), p("Result")]]
        for r in tests["discrimination"]["rows"]:
            rows.append(
                [
                    p(r["base_load_L"]),
                    p(r["extra_load_added"]),
                    p(r.get("indication_before_I")),
                    p(r.get("indication_after_I")),
                    p(r.get("displacement_mm")),
                    p(_fmt_bool_verdict(r.get("is_pass"))),
                ]
            )
        story.append(_styled_table(rows, [32 * mm, 30 * mm, 30 * mm, 30 * mm, 28 * mm, usable_w - 150 * mm]))

    if tests.get("sensitivity") and tests["sensitivity"]["rows"]:
        story.append(p(f"5.7 Sensitivity Test ({tests['sensitivity']['verdict']})", h2_style))
        rows = [[p(f"Base Load ({unit})"), p("Extra (MPE)"), p("Before (mm)"), p("After (mm)"), p("Disp (mm)"), p("Min (mm)"), p("Result")]]
        for r in tests["sensitivity"]["rows"]:
            rows.append(
                [
                    p(r["base_load_L"]),
                    p(r["extra_load_mpe"]),
                    p(r["midpoint_before_mm"]),
                    p(r["midpoint_after_mm"]),
                    p(r.get("displacement_mm")),
                    p(r["min_required_mm"]),
                    p(_fmt_bool_verdict(r.get("is_pass"))),
                ]
            )
        story.append(_styled_table(rows, [26 * mm, 24 * mm, 24 * mm, 24 * mm, 24 * mm, 24 * mm, usable_w - 146 * mm]))

    def _draw_footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#445566"))
        canvas.drawString(14 * mm, 10 * mm, f"{hdr['report_no']} (Rev {hdr['revision']}) | SHA-256: {sha256_digest}")
        canvas.drawRightString(A4[0] - 14 * mm, 10 * mm, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return buffer.getvalue()


@transaction.atomic
def approve_and_seal_report(report: TestReport, *, reviewer) -> TestReport:
    """Build snapshot, compute SHA-256, render A4 PDF, and approve/lock inside one transaction."""
    from apps.tests.services import update_overall_report_verdict

    locked_report = (
        TestReport.objects.select_for_update()
        .select_related("organization", "applicant", "manufacturer", "instrument", "tester")
        .get(pk=report.pk)
    )
    if locked_report.status != TestReport.WorkflowStatus.SUBMITTED:
        raise ValueError("Only Submitted reports can be approved.")

    verdict = update_overall_report_verdict(locked_report)
    if verdict not in (VerdictStatus.PASS, VerdictStatus.FAIL):
        raise ValueError(
            f"Cannot approve report: overall verdict is {verdict}. All applicable mandatory tests must be completed first."
        )

    approved_at = timezone.now()
    snapshot = build_approved_snapshot(locked_report, reviewer=reviewer, approved_at=approved_at)
    digest = compute_snapshot_sha256(snapshot)
    pdf_bytes = render_report_pdf(snapshot, sha256_digest=digest)

    safe_filename = f"{locked_report.report_no.replace('/', '_')}_rev{locked_report.revision}.pdf"
    locked_report.final_pdf.save(safe_filename, ContentFile(pdf_bytes), save=False)
    locked_report.approved_snapshot = snapshot
    locked_report.sha256_digest = digest
    locked_report.reviewer = reviewer
    locked_report.approved_at = approved_at
    locked_report.status = TestReport.WorkflowStatus.APPROVED
    locked_report.save(
        update_fields=[
            "status",
            "reviewer",
            "approved_at",
            "approved_snapshot",
            "sha256_digest",
            "final_pdf",
            "updated_at",
        ]
    )
    return locked_report
