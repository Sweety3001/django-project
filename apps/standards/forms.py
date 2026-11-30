"""Forms for OIML R 111 reference standard weight sets."""

from __future__ import annotations

from django import forms

from apps.standards.models import ReferenceStandard


class ReferenceStandardForm(forms.ModelForm):
    class Meta:
        model = ReferenceStandard
        fields = [
            "organization",
            "identifier",
            "description",
            "weight_class",
            "nominal_range_desc",
            "certificate_no",
            "calibrated_by",
            "calibration_date",
            "expiry_date",
            "is_active",
        ]
        widgets = {
            "calibration_date": forms.DateInput(attrs={"type": "date"}),
            "expiry_date": forms.DateInput(attrs={"type": "date"}),
        }
