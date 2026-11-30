"""OIML R 76-2 test report, reference standard snapshot, and verdict models."""

from __future__ import annotations

from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import IntegrityError, models, transaction
from django.db.models import F, Q
from django.utils import timezone
from simple_history.models import HistoricalRecords

from apps.accounts.models import Organization
from apps.core.models import EvaluationMode, VerdictStatus
from apps.core.validators import SafeUploadPath, validate_pdf_upload
from apps.instruments.models import Applicant, Instrument
from apps.standards.models import ReferenceStandard
from oiml.parameters import MassUnit as OimlMassUnit, to_grams


class ApprovedReportImmutableError(ValidationError):
    """Raised when attempting to modify or delete an approved/archived report or its test data."""


class TestReport(models.Model):
    """Master OIML R 76-2 test session / report header & workflow state."""

    class WorkflowStatus(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        SUBMITTED = "SUBMITTED", "Submitted for Review"
        CHANGES_REQUESTED = "CHANGES_REQUESTED", "Changes Requested"
        APPROVED = "APPROVED", "Approved & Locked"
        ARCHIVED = "ARCHIVED", "Archived / Superseded"

    report_no = models.CharField(max_length=80, unique=True, blank=True)
    revision = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1)])
    supersedes = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="superseded_by",
    )

    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="reports")
    applicant = models.ForeignKey(Applicant, on_delete=models.PROTECT, related_name="reports")
    manufacturer = models.ForeignKey(
        Applicant,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="manufactured_reports",
    )
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name="reports")
    reference_standards = models.ManyToManyField(
        ReferenceStandard,
        through="ReportReferenceStandard",
        related_name="reports",
    )

    evaluation_mode = models.CharField(
        max_length=15,
        choices=EvaluationMode.choices,
        default=EvaluationMode.TYPE_EVAL,
    )
    test_start_date = models.DateField()
    test_end_date = models.DateField(null=True, blank=True)
    test_location = models.CharField(max_length=255)

    ambient_temp_start_c = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    ambient_temp_end_c = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    rel_humidity_start_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
    )
    rel_humidity_end_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
    )
    pressure_hpa = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("500")), MaxValueValidator(Decimal("1200"))],
    )

    status = models.CharField(
        max_length=20,
        choices=WorkflowStatus.choices,
        default=WorkflowStatus.DRAFT,
    )
    tester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="tested_reports",
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_reports",
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    review_comments = models.TextField(blank=True)

    overall_verdict = models.CharField(
        max_length=12,
        choices=VerdictStatus.choices,
        default=VerdictStatus.INCOMPLETE,
    )
    approved_snapshot = models.JSONField(null=True, blank=True)
    sha256_digest = models.CharField(max_length=64, blank=True)
    final_pdf = models.FileField(
        upload_to=SafeUploadPath("approved_reports"),
        blank=True,
        null=True,
        validators=[validate_pdf_upload],
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["-test_start_date", "-created_at"]
        permissions = [
            ("submit_testreport", "Can submit test report for review"),
            ("approve_testreport", "Can approve and lock test report"),
            ("reject_testreport", "Can return test report for revision"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(reviewer__isnull=True) | ~Q(reviewer=F("tester")),
                name="chk_report_tester_ne_reviewer",
            ),
            models.CheckConstraint(
                condition=Q(test_end_date__isnull=True) | Q(test_end_date__gte=F("test_start_date")),
                name="chk_report_dates",
            ),
        ]
        indexes = [models.Index(fields=["status", "test_start_date"])]

    @property
    def is_locked(self) -> bool:
        return self.status in (self.WorkflowStatus.APPROVED, self.WorkflowStatus.ARCHIVED)

    def is_test_applicable(self, test_code: str) -> bool:
        """Return whether ``test_code`` applies to this report's instrument and mode."""
        if test_code == TestVerdict.TestCode.DISCRIMINATION:
            inst = self.instrument
            if inst.indication_type == Instrument.IndicationType.DIGITAL:
                # OIML R 76-1 Clause 3.8.2: digital discrimination applies only to TYPE_EVAL with d >= 5 mg
                d_grams = to_grams(inst.d, OimlMassUnit(inst.unit))
                return (
                    self.evaluation_mode == EvaluationMode.TYPE_EVAL
                    and d_grams >= Decimal("0.005")
                )
            return True
        if test_code == TestVerdict.TestCode.SENSITIVITY:
            return self.instrument.indication_type == Instrument.IndicationType.NON_SELF
        if test_code in UNIMPLEMENTED_TEST_REMARKS:
            return False
        return test_code in MANDATORY_REPORT_TEST_CODES

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        if self.pk:
            existing_status = (
                TestReport.objects.filter(pk=self.pk).values_list("status", flat=True).first()
            )
            if existing_status in (self.WorkflowStatus.APPROVED, self.WorkflowStatus.ARCHIVED):
                raise ApprovedReportImmutableError(
                    "Approved or archived reports cannot be edited. Create a new revision instead."
                )
        if self.reviewer_id and self.tester_id and self.reviewer_id == self.tester_id:
            errors["reviewer"] = "Reviewer must be a different user from the Tester (separation of duties)."
        if self.test_end_date and self.test_start_date and self.test_end_date < self.test_start_date:
            errors["test_end_date"] = "test_end_date cannot be earlier than test_start_date."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.pk and not (self.report_no or "").strip():
            year = self.test_start_date.year if self.test_start_date else timezone.localdate().year
            self.report_no = generate_next_report_no(year)
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.is_locked:
            raise ApprovedReportImmutableError(
                "Approved or archived reports cannot be deleted."
            )
        return super().delete(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.report_no} (Rev {self.revision}) - {self.instrument}"


class ReportNumberSequence(models.Model):
    """Per-year atomic counter for auto-generated report numbers (NAWI/YYYY/NNNN)."""

    year = models.PositiveSmallIntegerField(unique=True)
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-year"]
        constraints = [
            models.UniqueConstraint(fields=["year"], name="uq_report_number_sequence_year"),
        ]

    def __str__(self) -> str:
        return f"NAWI/{self.year}/{self.last_number:04d}"


def generate_next_report_no(year: int | None = None) -> str:
    """Atomically allocate the next per-year ``NAWI/<year>/<seq>`` report number."""
    target_year = year if year is not None else timezone.localdate().year
    with transaction.atomic():
        try:
            ReportNumberSequence.objects.get_or_create(
                year=target_year,
                defaults={"last_number": 0},
            )
        except IntegrityError:
            pass
        seq = ReportNumberSequence.objects.select_for_update().get(year=target_year)
        while True:
            seq.last_number += 1
            candidate = f"NAWI/{target_year}/{seq.last_number:04d}"
            if not TestReport.objects.filter(report_no=candidate).exists():
                break
        seq.save(update_fields=["last_number"])
        return candidate


class ReportReferenceStandard(models.Model):
    """Links a TestReport to a ReferenceStandard and snapshots certificate metadata."""

    report = models.ForeignKey(TestReport, on_delete=models.CASCADE, related_name="standard_links")
    reference_standard = models.ForeignKey(ReferenceStandard, on_delete=models.PROTECT, related_name="report_links")
    certificate_no_snapshot = models.CharField(max_length=100)
    expiry_date_snapshot = models.DateField()
    history = HistoricalRecords()

    class Meta:
        ordering = ["report", "reference_standard__identifier"]
        constraints = [
            models.UniqueConstraint(fields=["report", "reference_standard"], name="uq_report_ref_std"),
        ]

    def __str__(self) -> str:
        return f"{self.report.report_no} -> {self.reference_standard.identifier}"


class TestVerdict(models.Model):
    """Per-test summary verdict row matching OIML R 76-2 summary table."""

    class TestCode(models.TextChoices):
        ZERO_SETTING = "ZERO_SETTING", "Zero-setting & Zero-tracking (A.4.2)"
        WEIGHING = "WEIGHING", "Weighing Performance (A.4.4)"
        ECCENTRICITY = "ECCENTRICITY", "Eccentricity (A.4.7)"
        DISCRIMINATION = "DISCRIMINATION", "Discrimination (A.4.8)"
        REPEATABILITY = "REPEATABILITY", "Repeatability (A.4.10)"
        TARE = "TARE", "Tare Tests (A.4.6)"
        SENSITIVITY = "SENSITIVITY", "Sensitivity (A.4.9)"
        TEMPERATURE = "TEMPERATURE", "Temperature Tests (A.5.3 / B.2.1)"
        VOLTAGE = "VOLTAGE", "Voltage Variations (A.5.4 / B.2.3)"
        CREEP = "CREEP", "Creep & Zero Return (A.4.11)"
        SPAN_STABILITY = "SPAN_STABILITY", "Span Stability (B.4)"

    report = models.ForeignKey(TestReport, on_delete=models.CASCADE, related_name="verdicts")
    test_code = models.CharField(max_length=20, choices=TestCode.choices)
    is_applicable = models.BooleanField(default=True)
    status = models.CharField(max_length=12, choices=VerdictStatus.choices, default=VerdictStatus.INCOMPLETE)
    max_observed_error = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True)
    applicable_mpe = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True)
    remarks = models.TextField(blank=True)
    evaluated_at = models.DateTimeField(auto_now=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["report", "test_code"]
        constraints = [
            models.UniqueConstraint(fields=["report", "test_code"], name="uq_verdict_report_test_code"),
        ]

    def __str__(self) -> str:
        return f"{self.report.report_no} | {self.get_test_code_display()}: {self.status}"


MANDATORY_REPORT_TEST_CODES: tuple[str, ...] = (
    TestVerdict.TestCode.ZERO_SETTING,
    TestVerdict.TestCode.WEIGHING,
    TestVerdict.TestCode.ECCENTRICITY,
    TestVerdict.TestCode.REPEATABILITY,
    TestVerdict.TestCode.TARE,
    TestVerdict.TestCode.DISCRIMINATION,
)

UNIMPLEMENTED_TEST_REMARKS: dict[str, str] = {
    TestVerdict.TestCode.TEMPERATURE: "Not implemented (OIML R 76-1 A.5.3 / B.2.1).",
    TestVerdict.TestCode.VOLTAGE: "Not implemented (OIML R 76-1 A.5.4 / B.2.3).",
    TestVerdict.TestCode.CREEP: "Not implemented (OIML R 76-1 A.4.11).",
    TestVerdict.TestCode.SPAN_STABILITY: "Not implemented (OIML R 76-1 B.4).",
}

ALL_SEEDED_REPORT_TEST_CODES: tuple[str, ...] = (
    *MANDATORY_REPORT_TEST_CODES,
    TestVerdict.TestCode.SENSITIVITY,
    *UNIMPLEMENTED_TEST_REMARKS.keys(),
)


def ensure_report_verdicts(report: TestReport, *, sync_applicability: bool = False) -> list[TestVerdict]:
    """Create missing TestVerdict rows (INCOMPLETE when applicable, or NA when inapplicable/unimplemented).

    When ``sync_applicability=True`` and a test has not yet been evaluated
    (still INCOMPLETE or NA), refreshes its applicability, status, and remarks after
    report instrument or evaluation-mode edits.
    """
    verdicts: list[TestVerdict] = []
    for code in ALL_SEEDED_REPORT_TEST_CODES:
        applicable = report.is_test_applicable(code)
        target_status = VerdictStatus.INCOMPLETE if applicable else VerdictStatus.NA
        default_remark = ""
        if code in UNIMPLEMENTED_TEST_REMARKS:
            default_remark = UNIMPLEMENTED_TEST_REMARKS[code]
        elif code == TestVerdict.TestCode.SENSITIVITY and not applicable:
            default_remark = "Not applicable; applies only to non-self-indicating instruments (Clause 6.1 / A.4.9)."

        verdict_obj, created = TestVerdict.objects.get_or_create(
            report=report,
            test_code=code,
            defaults={
                "is_applicable": applicable,
                "status": target_status,
                "remarks": default_remark,
            },
        )
        if not created and sync_applicability and verdict_obj.status in (VerdictStatus.INCOMPLETE, VerdictStatus.NA):
            if (
                verdict_obj.is_applicable != applicable
                or verdict_obj.status != target_status
                or verdict_obj.remarks != default_remark
            ):
                verdict_obj.is_applicable = applicable
                verdict_obj.status = target_status
                verdict_obj.remarks = default_remark
                verdict_obj.save(update_fields=["is_applicable", "status", "remarks", "evaluated_at"])
        verdicts.append(verdict_obj)
    return verdicts
