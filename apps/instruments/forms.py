"""Forms for NAWI instruments, weighing ranges, and applicants."""

from __future__ import annotations

from django import forms
from django.forms import inlineformset_factory

from apps.instruments.models import Applicant, Instrument, InstrumentRange


class ApplicantForm(forms.ModelForm):
    class Meta:
        model = Applicant
        fields = ["name", "role", "contact_person", "email", "phone", "address"]
        widgets = {
            "address": forms.Textarea(attrs={"rows": 3}),
        }


class InstrumentForm(forms.ModelForm):
    """ModelForm delegating OIML R 76-1 n, e, d, Min, Max, and Class rules to Instrument.clean()."""

    class Meta:
        model = Instrument
        fields = [
            "make",
            "model_name",
            "serial_no",
            "type_approval_no",
            "accuracy_class",
            "indication_type",
            "range_mode",
            "has_auxiliary_device",
            "is_grading_instrument",
            "is_mechanical_digital",
            "unit",
            "max_capacity",
            "min_capacity",
            "d",
            "e",
            "n",
            "max_subtractive_tare",
            "max_additive_tare",
            "temp_min_c",
            "temp_max_c",
            "power_type",
            "nominal_voltage_v",
            "support_points_count",
            "declared_warmup_min",
        ]
        help_texts = {
            "n": "Leave blank to auto-calculate n = Max / e, or enter manually to cross-check.",
            "d": "Actual scale interval (must equal e unless an auxiliary device is fitted for Class I/II).",
            "e": "Verification scale interval in the form 1*10^k, 2*10^k, or 5*10^k.",
        }


InstrumentRangeFormSet = inlineformset_factory(
    Instrument,
    InstrumentRange,
    fields=["range_index", "unit", "min_capacity", "max_capacity", "d", "e", "n"],
    extra=1,
    can_delete=True,
)
