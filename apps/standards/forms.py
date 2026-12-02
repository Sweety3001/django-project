"""Forms for OIML R 111 reference standard weight sets."""

from __future__ import annotations

from crispy_bootstrap5.bootstrap5 import FloatingField
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Column, Fieldset, Layout, Row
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
            "calibration_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "expiry_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Fieldset(
                "Weight Set Identification",
                Row(
                    Column(FloatingField("organization"), css_class="col-md-6"),
                    Column(FloatingField("identifier"), css_class="col-md-6"),
                ),
                Row(
                    Column(FloatingField("description"), css_class="col-md-6"),
                    Column(FloatingField("weight_class"), css_class="col-md-3"),
                    Column(FloatingField("nominal_range_desc"), css_class="col-md-3"),
                ),
                css_class="nawi-fieldset",
            ),
            Fieldset(
                "Traceable Calibration Certificate",
                Row(
                    Column(FloatingField("certificate_no"), css_class="col-md-6"),
                    Column(FloatingField("calibrated_by"), css_class="col-md-6"),
                ),
                Row(
                    Column("calibration_date", css_class="col-md-4"),
                    Column("expiry_date", css_class="col-md-4"),
                    Column("is_active", css_class="col-md-4 d-flex align-items-end"),
                ),
                css_class="nawi-fieldset",
            ),
        )
