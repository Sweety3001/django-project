"""Laboratory organization and user role profile models."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords

from apps.core.validators import SafeUploadPath, validate_image_upload


class Organization(models.Model):
    """Testing laboratory or notified body issuing OIML R 76-2 test reports."""

    name = models.CharField(max_length=255)
    code = models.CharField(max_length=50, unique=True)
    accreditation_no = models.CharField(max_length=100, blank=True)
    address = models.TextField()
    country = models.CharField(max_length=100)
    logo = models.ImageField(
        upload_to=SafeUploadPath("org_logos"),
        blank=True,
        null=True,
        validators=[validate_image_upload],
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class UserProfile(models.Model):
    """Links Django auth users to an Organization and an RBAC role."""

    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Administrator"
        TESTER = "TESTER", "Tester / Inspector"
        REVIEWER = "REVIEWER", "Reviewer / Technical Signatory"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="members",
    )
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.TESTER)
    designation = models.CharField(max_length=120, blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["user__username"]

    def __str__(self) -> str:
        return f"{self.user.get_username()} ({self.get_role_display()})"
