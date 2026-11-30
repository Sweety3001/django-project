"""Shared choices, abstract base models, and audit trail for NAWI reports."""

from __future__ import annotations

from decimal import Decimal
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from simple_history.models import HistoricalRecords


class AccuracyClass(models.TextChoices):
    """OIML R 76-1 accuracy classes (Clause 3.1)."""

    CLASS_I = "I", "Class I (Special)"
    CLASS_II = "II", "Class II (High)"
    CLASS_III = "III", "Class III (Medium)"
    CLASS_IIII = "IIII", "Class IIII (Ordinary)"


class MassUnit(models.TextChoices):
    """Supported metric mass units."""

    MG = "mg", "mg"
    G = "g", "g"
    KG = "kg", "kg"
    T = "t", "t"


class VerdictStatus(models.TextChoices):
    """Test or report compliance status."""

    PASS = "PASS", "Pass"
    FAIL = "FAIL", "Fail"
    NA = "NA", "Not Applicable"
    INCOMPLETE = "INCOMPLETE", "Incomplete"


class EvaluationMode(models.TextChoices):
    """Inspection / evaluation stage determining MPE multiplier."""

    TYPE_EVAL = "TYPE_EVAL", "Type / Pattern Evaluation (R 76-2)"
    INITIAL = "INITIAL", "Initial Verification"
    IN_SERVICE = "IN_SERVICE", "In-Service Inspection (2x MPE)"


class Direction(models.TextChoices):
    """Loading direction for weighing and tare performance rows."""

    ASC = "ASC", "Increasing (Loading)"
    DESC = "DESC", "Decreasing (Unloading)"


class BaseMeasurementRow(models.Model):
    """Abstract base for OIML R 76-1 A.4.4.3 measurement rows."""

    load_L = models.DecimalField(
        max_digits=16,
        decimal_places=6,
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
    zero_error_E0 = models.DecimalField(
        max_digits=14,
        decimal_places=6,
        default=Decimal("0"),
    )

    # Computed server-side via oiml.errors
    pre_rounding_P = models.DecimalField(max_digits=16, decimal_places=6, null=True, blank=True, editable=False)
    error_E = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True, editable=False)
    corrected_error_Ec = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True, editable=False)
    mpe_limit = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True, editable=False)
    is_pass = models.BooleanField(null=True, blank=True, editable=False)
    history = HistoricalRecords(inherit=True)

    class Meta:
        abstract = True


class AuditLog(models.Model):
    """Append-only audit trail for compliance and data integrity."""

    report = models.ForeignKey(
        "reports.TestReport",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="audit_logs",
    )
    actor_role = models.CharField(max_length=30)
    action = models.CharField(max_length=50)
    target_model = models.CharField(max_length=80)
    target_id = models.CharField(max_length=64)
    old_values = models.JSONField(null=True, blank=True)
    new_values = models.JSONField(null=True, blank=True)
    reason = models.TextField(blank=True)
    source_ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"[{self.created_at:%Y-%m-%d %H:%M}] {self.actor} {self.action} {self.target_model}#{self.target_id}"
