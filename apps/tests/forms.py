"""Forms and dynamic inline formsets for the 7-step OIML R 76-2 test session wizard."""

from __future__ import annotations

from decimal import Decimal
from django import forms
from django.forms import inlineformset_factory

from apps.tests.models import (
    DiscriminationRow,
    DiscriminationTest,
    EccentricityRow,
    EccentricityTest,
    RepeatabilityRow,
    RepeatabilityTest,
    SensitivityRow,
    SensitivityTest,
    TareLoadRow,
    TareTest,
    WeighingLoadRow,
    WeighingPerformanceTest,
    ZeroSettingRow,
    ZeroSettingTest,
)


class ZeroSettingTestForm(forms.ModelForm):
    class Meta:
        model = ZeroSettingTest
        fields = [
            "zero_device_type",
            "pos_zero_range_pct",
            "neg_zero_range_pct",
            "zero_tracking_rate_d_per_s",
            "notes",
        ]
        widgets = {"notes": forms.Textarea(attrs={"rows": 2})}


ZeroSettingRowFormSet = inlineformset_factory(
    ZeroSettingTest,
    ZeroSettingRow,
    fields=["check_type", "preload_L", "indication_I", "delta_L"],
    extra=0,
    can_delete=True,
)


class TareTestForm(forms.ModelForm):
    tare_setting_load_T = forms.DecimalField(
        max_digits=16,
        decimal_places=6,
        required=False,
        label="Tare Setting Check Load (T)",
    )
    tare_setting_indication_I = forms.DecimalField(
        max_digits=16,
        decimal_places=6,
        required=False,
        initial=Decimal("0"),
        label="Indication after Tare (I)",
    )
    tare_setting_delta_L = forms.DecimalField(
        max_digits=12,
        decimal_places=6,
        required=False,
        label="Changeover Weights (ΔL)",
    )

    class Meta:
        model = TareTest
        fields = ["tare_device_type"]


TareLoadRowFormSet = inlineformset_factory(
    TareTest,
    TareLoadRow,
    fields=["tare_value_T", "direction", "step_order", "load_L", "indication_I", "delta_L"],
    extra=0,
    can_delete=True,
)


class WeighingPerformanceTestForm(forms.ModelForm):
    class Meta:
        model = WeighingPerformanceTest
        fields = ["ambient_temp_c", "initial_zero_E0", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 2})}


WeighingLoadRowFormSet = inlineformset_factory(
    WeighingPerformanceTest,
    WeighingLoadRow,
    fields=["step_order", "direction", "load_L", "indication_I", "delta_L"],
    extra=0,
    can_delete=True,
)


class EccentricityTestForm(forms.ModelForm):
    class Meta:
        model = EccentricityTest
        fields = ["test_load_L", "initial_zero_E0", "receptor_geometry"]


EccentricityRowFormSet = inlineformset_factory(
    EccentricityTest,
    EccentricityRow,
    fields=["position_code", "position_label", "load_L", "indication_I", "delta_L"],
    extra=0,
    can_delete=True,
)


class RepeatabilityTestForm(forms.ModelForm):
    class Meta:
        model = RepeatabilityTest
        fields = []


RepeatabilityRowFormSet = inlineformset_factory(
    RepeatabilityTest,
    RepeatabilityRow,
    fields=["series_label", "run_number", "load_L", "indication_I", "delta_L", "zero_error_E0"],
    extra=0,
    can_delete=True,
)


class DiscriminationTestForm(forms.ModelForm):
    class Meta:
        model = DiscriminationTest
        fields = []


DiscriminationRowFormSet = inlineformset_factory(
    DiscriminationTest,
    DiscriminationRow,
    fields=[
        "base_load_L",
        "extra_load_added",
        "indication_before_I",
        "indication_after_I",
        "displacement_mm",
        "full_mpe_displacement_mm",
    ],
    extra=0,
    can_delete=True,
)


class SensitivityTestForm(forms.ModelForm):
    class Meta:
        model = SensitivityTest
        fields = []


SensitivityRowFormSet = inlineformset_factory(
    SensitivityTest,
    SensitivityRow,
    fields=[
        "base_load_L",
        "extra_load_mpe",
        "midpoint_before_mm",
        "midpoint_after_mm",
        "min_required_mm",
    ],
    extra=0,
    can_delete=True,
)
