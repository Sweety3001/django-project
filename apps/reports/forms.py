"""Forms for creating and editing OIML R 76-2 TestReports."""

from __future__ import annotations

from django import forms

from apps.accounts.models import UserProfile
from apps.accounts.roles import ROLE_TO_GROUP
from apps.reports.models import TestReport
from apps.standards.models import ReferenceStandard


def _user_is_admin(user) -> bool:
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if user.is_superuser or user.groups.filter(name=ROLE_TO_GROUP[UserProfile.Role.ADMIN]).exists():
        return True
    profile = getattr(user, "profile", None)
    return bool(profile and profile.role == UserProfile.Role.ADMIN)


class TestReportForm(forms.ModelForm):
    reference_standards = forms.ModelMultipleChoiceField(
        queryset=ReferenceStandard.objects.filter(is_active=True),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Select calibrated reference standard weight sets used in this test session.",
    )

    class Meta:
        model = TestReport
        fields = [
            "report_no",
            "organization",
            "applicant",
            "manufacturer",
            "instrument",
            "evaluation_mode",
            "test_start_date",
            "test_end_date",
            "test_location",
            "ambient_temp_start_c",
            "ambient_temp_end_c",
            "rel_humidity_start_pct",
            "rel_humidity_end_pct",
            "pressure_hpa",
        ]
        widgets = {
            "test_start_date": forms.DateInput(attrs={"type": "date"}),
            "test_end_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["report_no"].required = False
        if not _user_is_admin(user):
            self.fields["report_no"].disabled = True
            self.fields["report_no"].help_text = (
                "Auto-generated per year (e.g. NAWI/2026/0001). Editable by Admins only."
            )
        else:
            self.fields["report_no"].help_text = (
                "Leave blank to auto-generate (NAWI/YYYY/NNNN), or enter a custom number."
            )
