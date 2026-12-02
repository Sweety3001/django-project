"""Forms for NAWI instruments, weighing ranges, and applicants."""

from __future__ import annotations

from crispy_bootstrap5.bootstrap5 import FloatingField
from crispy_forms.bootstrap import AppendedText
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Column, Fieldset, Layout, Row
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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Fieldset(
                "Organization & Role",
                Row(
                    Column(FloatingField("name"), css_class="col-md-8"),
                    Column(FloatingField("role"), css_class="col-md-4"),
                ),
                css_class="nawi-fieldset",
            ),
            Fieldset(
                "Contact Details",
                Row(
                    Column(FloatingField("contact_person"), css_class="col-md-4"),
                    Column(FloatingField("email"), css_class="col-md-4"),
                    Column(FloatingField("phone"), css_class="col-md-4"),
                ),
                "address",
                css_class="nawi-fieldset",
            ),
        )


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
            "accuracy_class": "OIML R 76-1 Class I (Special), II (High), III (Medium), or IIII (Ordinary) determining n and Table 6 MPE.",
            "n": "n = Max / e, calculated automatically if left blank.",
            "d": "Actual scale interval (must equal e unless a Class I/II auxiliary indicating device is fitted).",
            "e": "Verification scale interval in the form 1×10^k, 2×10^k, or 5×10^k.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        unit_label = (self.data.get("unit") if self.is_bound else None) or getattr(self.instance, "unit", None) or "g"
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Fieldset(
                "Identification & Classification",
                Row(
                    Column(FloatingField("make"), css_class="col-md-4"),
                    Column(FloatingField("model_name"), css_class="col-md-4"),
                    Column(FloatingField("serial_no"), css_class="col-md-4"),
                ),
                Row(
                    Column(FloatingField("type_approval_no"), css_class="col-md-4"),
                    Column(FloatingField("accuracy_class"), css_class="col-md-3"),
                    Column(FloatingField("indication_type"), css_class="col-md-3"),
                    Column(FloatingField("range_mode"), css_class="col-md-2"),
                ),
                css_class="nawi-fieldset",
            ),
            Fieldset(
                "Metrological Parameters (OIML R 76-1 Table 3)",
                Row(
                    Column("unit", css_class="col-md-2"),
                    Column(AppendedText("max_capacity", unit_label), css_class="col-md-3"),
                    Column(AppendedText("min_capacity", unit_label), css_class="col-md-3"),
                    Column(AppendedText("d", unit_label), css_class="col-md-2"),
                    Column(AppendedText("e", unit_label), css_class="col-md-2"),
                ),
                Row(
                    Column("n", css_class="col-md-4"),
                ),
                css_class="nawi-fieldset",
            ),
            Fieldset(
                "Tare Capacities & Device Options",
                Row(
                    Column(AppendedText("max_subtractive_tare", unit_label), css_class="col-md-6"),
                    Column(AppendedText("max_additive_tare", unit_label), css_class="col-md-6"),
                ),
                Row(
                    Column("has_auxiliary_device", css_class="col-md-4"),
                    Column("is_grading_instrument", css_class="col-md-4"),
                    Column("is_mechanical_digital", css_class="col-md-4"),
                ),
                css_class="nawi-fieldset",
            ),
            Fieldset(
                "Operating Environment & Supply",
                Row(
                    Column("temp_min_c", css_class="col-md-3"),
                    Column("temp_max_c", css_class="col-md-3"),
                    Column("power_type", css_class="col-md-3"),
                    Column("nominal_voltage_v", css_class="col-md-3"),
                ),
                Row(
                    Column("support_points_count", css_class="col-md-3"),
                    Column("declared_warmup_min", css_class="col-md-3"),
                ),
                css_class="nawi-fieldset",
            ),
        )


InstrumentRangeFormSet = inlineformset_factory(
    Instrument,
    InstrumentRange,
    fields=["range_index", "unit", "min_capacity", "max_capacity", "d", "e", "n"],
    extra=1,
    can_delete=True,
)
