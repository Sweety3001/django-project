"""OIML R 76-2 per-test data sheet and measurement row models."""

from __future__ import annotations

from decimal import Decimal
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from simple_history.models import HistoricalRecords

from apps.core.models import BaseMeasurementRow, Direction, VerdictStatus
from apps.instruments.models import InstrumentRange
from apps.reports.models import TestReport


class ZeroSettingTest(models.Model):
    """Zero-setting & zero-tracking test sheet (R 76-1 Clause 4.5, A.4.2)."""

    class ZeroDeviceType(models.TextChoices):
        INITIAL = "INITIAL", "Initial zero-setting"
        SEMI_AUTO = "SEMI_AUTO", "Semi-automatic zero-setting"
        AUTO = "AUTO", "Automatic zero-setting"
        TRACKING = "ZERO_TRACKING", "Zero-tracking"

    report = models.OneToOneField(TestReport, on_delete=models.CASCADE, related_name="zero_setting_test")
    zero_device_type = models.CharField(max_length=20, choices=ZeroDeviceType.choices, default=ZeroDeviceType.SEMI_AUTO)
    pos_zero_range_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
    )
    neg_zero_range_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
    )
    zero_tracking_rate_d_per_s = models.DecimalField(
        max_digits=6,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    notes = models.TextField(blank=True)
    verdict = models.CharField(max_length=12, choices=VerdictStatus.choices, default=VerdictStatus.INCOMPLETE)
    history = HistoricalRecords()

    class Meta:
        ordering = ["report"]

    def __str__(self) -> str:
        return f"Zero-Setting ({self.report.report_no}): {self.verdict}"


class ZeroSettingRow(models.Model):
    """Individual zero-setting / zero-indicator accuracy measurement."""

    class CheckType(models.TextChoices):
        ACCURACY = "ACCURACY", "Zero-setting accuracy"
        ZERO_INDICATOR = "ZERO_INDICATOR", "Zero-indicating device"
        TRACKING = "TRACKING", "Zero-tracking check"

    test = models.ForeignKey(ZeroSettingTest, on_delete=models.CASCADE, related_name="rows")
    check_type = models.CharField(max_length=20, choices=CheckType.choices, default=CheckType.ACCURACY)
    preload_L = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        default=Decimal("0"),
        validators=[MinValueValidator(Decimal("0"))],
    )
    indication_I = models.DecimalField(max_digits=16, decimal_places=6)
    delta_L = models.DecimalField(
        max_digits=12,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    zero_error_E0 = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True, editable=False)
    max_allowed_error = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True, editable=False)
    is_pass = models.BooleanField(null=True, blank=True, editable=False)
    history = HistoricalRecords()

    class Meta:
        ordering = ["test", "id"]

    def __str__(self) -> str:
        return f"{self.test.report.report_no} | {self.check_type} (I={self.indication_I})"


class WeighingPerformanceTest(models.Model):
    """Weighing performance test sheet (R 76-1 Clause 3.5, A.4.4)."""

    report = models.OneToOneField(TestReport, on_delete=models.CASCADE, related_name="weighing_test")
    ambient_temp_c = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    initial_zero_E0 = models.DecimalField(max_digits=14, decimal_places=6, default=Decimal("0"))
    notes = models.TextField(blank=True)
    verdict = models.CharField(max_length=12, choices=VerdictStatus.choices, default=VerdictStatus.INCOMPLETE)
    history = HistoricalRecords()

    class Meta:
        ordering = ["report"]

    def __str__(self) -> str:
        return f"Weighing Performance ({self.report.report_no}): {self.verdict}"


class WeighingLoadRow(BaseMeasurementRow):
    """Ascending or descending load step in a weighing performance test."""

    test = models.ForeignKey(WeighingPerformanceTest, on_delete=models.CASCADE, related_name="rows")
    instrument_range = models.ForeignKey(InstrumentRange, on_delete=models.PROTECT, null=True, blank=True)
    step_order = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    direction = models.CharField(max_length=4, choices=Direction.choices, default=Direction.ASC)

    class Meta:
        ordering = ["test", "direction", "step_order"]
        constraints = [
            models.UniqueConstraint(fields=["test", "direction", "step_order"], name="uq_weighing_step"),
        ]

    def __str__(self) -> str:
        return f"{self.test.report.report_no} | {self.direction} #{self.step_order} (L={self.load_L})"


class EccentricityTest(models.Model):
    """Eccentricity / off-center loading test sheet (R 76-1 Clause 3.6.2, A.4.7)."""

    report = models.OneToOneField(TestReport, on_delete=models.CASCADE, related_name="eccentricity_test")
    test_load_L = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    initial_zero_E0 = models.DecimalField(max_digits=14, decimal_places=6, default=Decimal("0"))
    receptor_geometry = models.CharField(max_length=100, blank=True)
    verdict = models.CharField(max_length=12, choices=VerdictStatus.choices, default=VerdictStatus.INCOMPLETE)
    history = HistoricalRecords()

    class Meta:
        ordering = ["report"]

    def __str__(self) -> str:
        return f"Eccentricity ({self.report.report_no}): {self.verdict}"


class EccentricityRow(BaseMeasurementRow):
    """Single position measurement in an eccentricity test."""

    test = models.ForeignKey(EccentricityTest, on_delete=models.CASCADE, related_name="rows")
    position_code = models.CharField(max_length=20)
    position_label = models.CharField(max_length=80)

    class Meta:
        ordering = ["test", "position_code"]
        constraints = [
            models.UniqueConstraint(fields=["test", "position_code"], name="uq_eccentricity_pos"),
        ]

    def __str__(self) -> str:
        return f"{self.test.report.report_no} | {self.position_code} (L={self.load_L})"


class DiscriminationTest(models.Model):
    """Discrimination test sheet (R 76-1 Clause 3.8, A.4.8)."""

    report = models.OneToOneField(TestReport, on_delete=models.CASCADE, related_name="discrimination_test")
    verdict = models.CharField(max_length=12, choices=VerdictStatus.choices, default=VerdictStatus.INCOMPLETE)
    history = HistoricalRecords()

    class Meta:
        ordering = ["report"]

    def __str__(self) -> str:
        return f"Discrimination ({self.report.report_no}): {self.verdict}"


class DiscriminationRow(models.Model):
    """Single base-load discrimination observation."""

    test = models.ForeignKey(DiscriminationTest, on_delete=models.CASCADE, related_name="rows")
    base_load_L = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0"))],
    )
    indication_before_I = models.DecimalField(max_digits=16, decimal_places=6, null=True, blank=True)
    extra_load_added = models.DecimalField(
        max_digits=12,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    indication_after_I = models.DecimalField(max_digits=16, decimal_places=6, null=True, blank=True)
    displacement_mm = models.DecimalField(
        max_digits=8,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    full_mpe_displacement_mm = models.DecimalField(
        max_digits=8,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    required_threshold = models.CharField(max_length=80, blank=True)
    is_pass = models.BooleanField(null=True, blank=True, editable=False)
    history = HistoricalRecords()

    class Meta:
        ordering = ["test", "base_load_L"]

    def __str__(self) -> str:
        return f"{self.test.report.report_no} | Discrimination @ {self.base_load_L}"


class RepeatabilityTest(models.Model):
    """Repeatability test sheet (R 76-1 Clause 3.6.1, A.4.10)."""

    report = models.OneToOneField(TestReport, on_delete=models.CASCADE, related_name="repeatability_test")
    verdict = models.CharField(max_length=12, choices=VerdictStatus.choices, default=VerdictStatus.INCOMPLETE)
    history = HistoricalRecords()

    class Meta:
        ordering = ["report"]

    def __str__(self) -> str:
        return f"Repeatability ({self.report.report_no}): {self.verdict}"


class RepeatabilityRow(BaseMeasurementRow):
    """Single repeated weighing measurement within a repeatability series."""

    test = models.ForeignKey(RepeatabilityTest, on_delete=models.CASCADE, related_name="rows")
    series_label = models.CharField(max_length=40)
    run_number = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["test", "series_label", "run_number"]
        constraints = [
            models.UniqueConstraint(fields=["test", "series_label", "run_number"], name="uq_repeatability_run"),
        ]

    def __str__(self) -> str:
        return f"{self.test.report.report_no} | {self.series_label} #{self.run_number}"


class TareTest(models.Model):
    """Tare device accuracy & net weighing test sheet (R 76-1 Clause 4.6, A.4.6)."""

    class TareDeviceType(models.TextChoices):
        SUBTRACTIVE = "SUBTRACTIVE", "Subtractive tare"
        ADDITIVE = "ADDITIVE", "Additive tare"
        PRESET = "PRESET", "Preset tare"
        TARE_WEIGHING = "TARE_WEIGHING", "Tare weighing device"

    report = models.OneToOneField(TestReport, on_delete=models.CASCADE, related_name="tare_test")
    tare_device_type = models.CharField(max_length=20, choices=TareDeviceType.choices, default=TareDeviceType.SUBTRACTIVE)
    tare_setting_error_ET = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True, editable=False)
    tare_setting_limit = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True, editable=False)
    tare_setting_pass = models.BooleanField(null=True, blank=True, editable=False)
    verdict = models.CharField(max_length=12, choices=VerdictStatus.choices, default=VerdictStatus.INCOMPLETE)
    history = HistoricalRecords()

    class Meta:
        ordering = ["report"]

    def __str__(self) -> str:
        return f"Tare ({self.report.report_no}): {self.verdict}"


class TareLoadRow(BaseMeasurementRow):
    """Net load weighing row with an active tare value T (load_L holds L_net)."""

    test = models.ForeignKey(TareTest, on_delete=models.CASCADE, related_name="rows")
    tare_value_T = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    direction = models.CharField(max_length=4, choices=Direction.choices, default=Direction.ASC)
    step_order = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["test", "tare_value_T", "direction", "step_order"]
        constraints = [
            models.UniqueConstraint(
                fields=["test", "tare_value_T", "direction", "step_order"],
                name="uq_tare_load_step",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.test.report.report_no} | T={self.tare_value_T}, {self.direction} #{self.step_order}"


class SensitivityTest(models.Model):
    """Sensitivity test sheet for non-self-indicating instruments (R 76-1 Clause 6.1, A.4.9)."""

    report = models.OneToOneField(TestReport, on_delete=models.CASCADE, related_name="sensitivity_test")
    verdict = models.CharField(max_length=12, choices=VerdictStatus.choices, default=VerdictStatus.NA)
    history = HistoricalRecords()

    class Meta:
        ordering = ["report"]

    def __str__(self) -> str:
        return f"Sensitivity ({self.report.report_no}): {self.verdict}"


class SensitivityRow(models.Model):
    """Single base-load linear displacement observation for sensitivity."""

    test = models.ForeignKey(SensitivityTest, on_delete=models.CASCADE, related_name="rows")
    base_load_L = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0"))],
    )
    extra_load_mpe = models.DecimalField(
        max_digits=12,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    midpoint_before_mm = models.DecimalField(max_digits=8, decimal_places=3)
    midpoint_after_mm = models.DecimalField(max_digits=8, decimal_places=3)
    displacement_mm = models.DecimalField(max_digits=8, decimal_places=3, null=True, blank=True, editable=False)
    min_required_mm = models.DecimalField(
        max_digits=8,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    is_pass = models.BooleanField(null=True, blank=True, editable=False)
    history = HistoricalRecords()

    class Meta:
        ordering = ["test", "base_load_L"]

    def __str__(self) -> str:
        return f"{self.test.report.report_no} | Sensitivity @ {self.base_load_L}"


class TemperatureTest(models.Model):
    """Static temperatures and no-load temperature drift test sheet (A.5.3 / B.2.1)."""

    report = models.OneToOneField(TestReport, on_delete=models.CASCADE, related_name="temperature_test")
    chamber_id = models.CharField(max_length=80, blank=True)
    max_zero_drift_rate = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True, editable=False)
    verdict = models.CharField(max_length=12, choices=VerdictStatus.choices, default=VerdictStatus.INCOMPLETE)
    history = HistoricalRecords()

    class Meta:
        ordering = ["report"]

    def __str__(self) -> str:
        return f"Temperature ({self.report.report_no}): {self.verdict}"


class TemperatureLoadRow(BaseMeasurementRow):
    """Load step (or zero reading at L=0) at a stabilized chamber temperature."""

    test = models.ForeignKey(TemperatureTest, on_delete=models.CASCADE, related_name="rows")
    step_index = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    chamber_temp_c = models.DecimalField(max_digits=5, decimal_places=2)
    stabilization_hours = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    direction = models.CharField(max_length=4, choices=Direction.choices, default=Direction.ASC)

    class Meta:
        ordering = ["test", "step_index", "direction", "load_L"]

    def __str__(self) -> str:
        return f"{self.test.report.report_no} | {self.chamber_temp_c}°C L={self.load_L}"


class VoltageVariationTest(models.Model):
    """Power supply voltage variations test sheet (A.5.4 / B.2.3)."""

    report = models.OneToOneField(TestReport, on_delete=models.CASCADE, related_name="voltage_test")
    supply_mode = models.CharField(max_length=20, default="AC_MAINS")
    nominal_voltage_v = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.1"))],
    )
    verdict = models.CharField(max_length=12, choices=VerdictStatus.choices, default=VerdictStatus.INCOMPLETE)
    history = HistoricalRecords()

    class Meta:
        ordering = ["report"]

    def __str__(self) -> str:
        return f"Voltage Variations ({self.report.report_no}): {self.verdict}"


class VoltageLoadRow(BaseMeasurementRow):
    """Load step at a specific supply test voltage."""

    test = models.ForeignKey(VoltageVariationTest, on_delete=models.CASCADE, related_name="rows")
    test_voltage_v = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
    )
    frequency_hz = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    direction = models.CharField(max_length=4, choices=Direction.choices, default=Direction.ASC)

    class Meta:
        ordering = ["test", "test_voltage_v", "direction", "load_L"]

    def __str__(self) -> str:
        return f"{self.test.report.report_no} | {self.test_voltage_v}V L={self.load_L}"


class CreepTest(models.Model):
    """Creep (30-min / 4-hr) and zero return test sheet (A.4.11)."""

    report = models.OneToOneField(TestReport, on_delete=models.CASCADE, related_name="creep_test")
    test_load_L = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    terminated_at_30min = models.BooleanField(default=False)
    temp_start_c = models.DecimalField(max_digits=5, decimal_places=2)
    temp_end_c = models.DecimalField(max_digits=5, decimal_places=2)
    zero_before_P0 = models.DecimalField(max_digits=16, decimal_places=6)
    zero_after_P0 = models.DecimalField(max_digits=16, decimal_places=6)
    zero_return_diff = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True, editable=False)
    zero_return_pass = models.BooleanField(null=True, blank=True, editable=False)
    verdict = models.CharField(max_length=12, choices=VerdictStatus.choices, default=VerdictStatus.INCOMPLETE)
    history = HistoricalRecords()

    class Meta:
        ordering = ["report"]

    def __str__(self) -> str:
        return f"Creep & Zero Return ({self.report.report_no}): {self.verdict}"


class CreepObservationRow(models.Model):
    """Timed observation during a creep test (0, 15, 30, ..., 240 min)."""

    test = models.ForeignKey(CreepTest, on_delete=models.CASCADE, related_name="rows")
    elapsed_minutes = models.PositiveSmallIntegerField(validators=[MaxValueValidator(240)])
    indication_I = models.DecimalField(max_digits=16, decimal_places=6)
    delta_L = models.DecimalField(
        max_digits=12,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    pre_rounding_P = models.DecimalField(max_digits=16, decimal_places=6, null=True, blank=True, editable=False)
    creep_delta_P = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True, editable=False)
    is_pass = models.BooleanField(null=True, blank=True, editable=False)
    history = HistoricalRecords()

    class Meta:
        ordering = ["test", "elapsed_minutes"]
        constraints = [
            models.UniqueConstraint(fields=["test", "elapsed_minutes"], name="uq_creep_elapsed"),
        ]

    def __str__(self) -> str:
        return f"{self.test.report.report_no} | t={self.elapsed_minutes}m (I={self.indication_I})"


class SpanStabilityTest(models.Model):
    """Long-term span stability test sheet (R 76-1 Clause 5.3.3, B.4)."""

    report = models.OneToOneField(TestReport, on_delete=models.CASCADE, related_name="span_stability_test")
    test_load_L = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    max_inter_run_diff = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True, editable=False)
    allowed_inter_run_diff = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True, editable=False)
    verdict = models.CharField(max_length=12, choices=VerdictStatus.choices, default=VerdictStatus.INCOMPLETE)
    history = HistoricalRecords()

    class Meta:
        ordering = ["report"]

    def __str__(self) -> str:
        return f"Span Stability ({self.report.report_no}): {self.verdict}"


class SpanStabilityRunRow(BaseMeasurementRow):
    """Single measurement run in a multi-day span stability test."""

    test = models.ForeignKey(SpanStabilityTest, on_delete=models.CASCADE, related_name="rows")
    run_index = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    measured_at = models.DateTimeField()
    ambient_temp_c = models.DecimalField(max_digits=5, decimal_places=2)
    rel_humidity_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
    )

    class Meta:
        ordering = ["test", "run_index"]
        constraints = [
            models.UniqueConstraint(fields=["test", "run_index"], name="uq_span_run_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.test.report.report_no} | Span Run #{self.run_index}"
