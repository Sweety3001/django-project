"""Applicant/manufacturer and NAWI instrument models with OIML R 76-1 validation."""

from __future__ import annotations

from decimal import Decimal
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from simple_history.models import HistoricalRecords

from apps.core.models import AccuracyClass, MassUnit
from oiml.parameters import (
    AccuracyClass as OimlAccuracyClass,
    InstrumentParameters,
    MassUnit as OimlMassUnit,
    validate_instrument_parameters,
)


class Applicant(models.Model):
    """Applicant and/or manufacturer of a Non-Automatic Weighing Instrument."""

    class PartyRole(models.TextChoices):
        APPLICANT = "APPLICANT", "Applicant"
        MANUFACTURER = "MANUFACTURER", "Manufacturer"
        BOTH = "BOTH", "Applicant & Manufacturer"

    name = models.CharField(max_length=255)
    role = models.CharField(max_length=20, choices=PartyRole.choices, default=PartyRole.BOTH)
    address = models.TextField()
    contact_person = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["name"])]

    def __str__(self) -> str:
        return self.name


class Instrument(models.Model):
    """Non-Automatic Weighing Instrument (NAWI) metrological specification."""

    class IndicationType(models.TextChoices):
        DIGITAL = "DIGITAL", "Self-indicating (Digital)"
        ANALOGUE = "ANALOGUE", "Self-indicating (Analogue)"
        NON_SELF = "NON_SELF", "Non-self-indicating"

    class RangeMode(models.TextChoices):
        SINGLE = "SINGLE", "Single Range"
        MULTI_INTERVAL = "MULTI_INTERVAL", "Multi-interval"
        MULTIPLE_RANGE = "MULTIPLE_RANGE", "Multiple Range"

    class PowerType(models.TextChoices):
        AC_MAINS = "AC_MAINS", "AC Mains"
        DC_EXT = "DC_EXT", "External DC"
        BATTERY = "BATTERY", "Internal / Rechargeable Battery"
        NONE = "NONE", "None (Mechanical)"

    make = models.CharField(max_length=150)
    model_name = models.CharField(max_length=150)
    serial_no = models.CharField(max_length=100)
    type_approval_no = models.CharField(max_length=100, blank=True)

    accuracy_class = models.CharField(max_length=4, choices=AccuracyClass.choices)
    indication_type = models.CharField(max_length=15, choices=IndicationType.choices, default=IndicationType.DIGITAL)
    range_mode = models.CharField(max_length=20, choices=RangeMode.choices, default=RangeMode.SINGLE)
    has_auxiliary_device = models.BooleanField(default=False)
    is_grading_instrument = models.BooleanField(default=False)
    is_mechanical_digital = models.BooleanField(
        default=False,
        help_text="Mechanical instrument with digital indication (Clause 4.6.3 tare-balance limit ±0.5 d).",
    )

    unit = models.CharField(max_length=5, choices=MassUnit.choices, default=MassUnit.KG)
    max_capacity = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    min_capacity = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    d = models.DecimalField(
        max_digits=14,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    e = models.DecimalField(
        max_digits=14,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    n = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="Number of verification scale intervals (Max / e). Auto-populated on clean() if blank.",
    )

    max_subtractive_tare = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    max_additive_tare = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    temp_min_c = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("-10.00"))
    temp_max_c = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("40.00"))
    nominal_voltage_v = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.1"))],
    )
    power_type = models.CharField(max_length=20, choices=PowerType.choices, default=PowerType.AC_MAINS)
    support_points_count = models.PositiveSmallIntegerField(default=4, validators=[MinValueValidator(1)])
    declared_warmup_min = models.PositiveSmallIntegerField(default=30)
    created_at = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["make", "model_name", "serial_no"]
        constraints = [
            models.UniqueConstraint(
                fields=["make", "model_name", "serial_no"],
                name="uq_instrument_make_model_serial",
            ),
            models.CheckConstraint(
                condition=Q(max_capacity__gt=F("min_capacity")),
                name="chk_inst_max_gt_min",
            ),
            models.CheckConstraint(
                condition=Q(e__gte=F("d")),
                name="chk_inst_e_gte_d",
            ),
            models.CheckConstraint(
                condition=Q(temp_max_c__gt=F("temp_min_c")),
                name="chk_inst_temp_range",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        errors: dict[str, list[str]] = {}

        if self.temp_max_c is not None and self.temp_min_c is not None:
            if self.temp_max_c <= self.temp_min_c:
                errors.setdefault("temp_max_c", []).append("temp_max_c must be greater than temp_min_c.")

        if self.max_subtractive_tare is not None and self.max_capacity is not None:
            if self.max_subtractive_tare > self.max_capacity:
                errors.setdefault("max_subtractive_tare", []).append(
                    "max_subtractive_tare cannot exceed max_capacity."
                )

        if all(
            v is not None
            for v in (self.accuracy_class, self.max_capacity, self.min_capacity, self.d, self.e, self.unit)
        ):
            params = InstrumentParameters(
                accuracy_class=OimlAccuracyClass(self.accuracy_class),
                max_capacity=self.max_capacity,
                min_capacity=self.min_capacity,
                d=self.d,
                e=self.e,
                unit=OimlMassUnit(self.unit),
                has_auxiliary_device=self.has_auxiliary_device,
                is_multi_interval=(self.range_mode == self.RangeMode.MULTI_INTERVAL),
                is_grading_instrument=self.is_grading_instrument,
            )
            result = validate_instrument_parameters(params)

            if result.n is not None:
                if self.n is None:
                    self.n = result.n
                elif self.n != result.n:
                    errors.setdefault("n", []).append(
                        f"n ({self.n}) does not match Max / e ({result.n})."
                    )

            if not result.is_valid:
                errors.setdefault("__all__", []).extend(result.errors)

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.make} {self.model_name} (S/N: {self.serial_no}, Class {self.accuracy_class})"


class InstrumentRange(models.Model):
    """Partial weighing range for multi-interval or multiple-range NAWIs."""

    instrument = models.ForeignKey(Instrument, on_delete=models.CASCADE, related_name="ranges")
    range_index = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    unit = models.CharField(max_length=5, choices=MassUnit.choices, default=MassUnit.KG)
    min_capacity = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    max_capacity = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    d = models.DecimalField(
        max_digits=14,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    e = models.DecimalField(
        max_digits=14,
        decimal_places=6,
        validators=[MinValueValidator(Decimal("0.000001"))],
    )
    n = models.PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1)])
    history = HistoricalRecords()

    class Meta:
        ordering = ["instrument", "range_index"]
        constraints = [
            models.UniqueConstraint(fields=["instrument", "range_index"], name="uq_instrument_range_idx"),
            models.CheckConstraint(condition=Q(max_capacity__gt=F("min_capacity")), name="chk_range_max_gt_min"),
            models.CheckConstraint(condition=Q(e__gte=F("d")), name="chk_range_e_gte_d"),
        ]

    def clean(self) -> None:
        super().clean()
        if not self.instrument_id:
            return
        params = InstrumentParameters(
            accuracy_class=OimlAccuracyClass(self.instrument.accuracy_class),
            max_capacity=self.max_capacity,
            min_capacity=self.min_capacity,
            d=self.d,
            e=self.e,
            unit=OimlMassUnit(self.unit),
            has_auxiliary_device=self.instrument.has_auxiliary_device,
            is_multi_interval=(self.instrument.range_mode == Instrument.RangeMode.MULTI_INTERVAL),
            is_grading_instrument=self.instrument.is_grading_instrument,
        )
        result = validate_instrument_parameters(params)
        errors: dict[str, list[str]] = {}
        if result.n is not None:
            if self.n is None:
                self.n = result.n
            elif self.n != result.n:
                errors.setdefault("n", []).append(f"n ({self.n}) does not match Max / e ({result.n}).")
        if not result.is_valid:
            errors.setdefault("__all__", []).extend(result.errors)
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.instrument} - Range {self.range_index} (Max {self.max_capacity} {self.unit})"
