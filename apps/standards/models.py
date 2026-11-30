"""Calibrated reference standard weight sets and test equipment models."""

from __future__ import annotations

from datetime import date
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from simple_history.models import HistoricalRecords

from apps.accounts.models import Organization


class ReferenceStandard(models.Model):
    """Calibrated OIML R 111 reference weight set or traceable test equipment."""

    class WeightClass(models.TextChoices):
        E1 = "E1", "OIML E1"
        E2 = "E2", "OIML E2"
        F1 = "F1", "OIML F1"
        F2 = "F2", "OIML F2"
        M1 = "M1", "OIML M1"
        M2 = "M2", "OIML M2"

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="reference_standards",
    )
    identifier = models.CharField(max_length=80)
    description = models.CharField(max_length=255)
    weight_class = models.CharField(max_length=5, choices=WeightClass.choices)
    nominal_range_desc = models.CharField(max_length=100)
    certificate_no = models.CharField(max_length=100)
    calibrated_by = models.CharField(max_length=200, blank=True)
    calibration_date = models.DateField()
    expiry_date = models.DateField()
    is_active = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["identifier"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "identifier"],
                name="uq_ref_std_org_id",
            ),
            models.CheckConstraint(
                condition=Q(expiry_date__gt=F("calibration_date")),
                name="chk_ref_std_dates",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.calibration_date and self.expiry_date and self.expiry_date <= self.calibration_date:
            raise ValidationError({"expiry_date": "expiry_date must be after calibration_date."})

    def is_expired_on(self, check_date: date | None = None) -> bool:
        target = check_date or date.today()
        return self.expiry_date < target

    def __str__(self) -> str:
        return f"{self.identifier} ({self.weight_class}) - Cert {self.certificate_no}"
