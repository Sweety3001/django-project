from __future__ import annotations

from django.urls import path

from apps.tests.views import (
    InstrumentSummaryJsonView,
    WizardPreviewView,
    WizardProposeLoadsView,
    WizardStep1CreateView,
    WizardStep1UpdateView,
    WizardStep2ZeroTareView,
    WizardStep3WeighingView,
    WizardStep4EccentricityView,
    WizardStep5RepeatabilityView,
    WizardStep6DiscriminationView,
    WizardStep7ReviewView,
    WizardStepSensitivityView,
)

app_name = "tests"

urlpatterns = [
    path("wizard/", WizardStep1CreateView.as_view(), name="wizard_start"),
    path("wizard/instrument-info/<int:instrument_id>/", InstrumentSummaryJsonView.as_view(), name="instrument_info"),
    path("<int:report_id>/wizard/step-1/", WizardStep1UpdateView.as_view(), name="wizard_step1_edit"),
    path("<int:report_id>/wizard/step-2/", WizardStep2ZeroTareView.as_view(), name="wizard_step2"),
    path("<int:report_id>/wizard/step-3/", WizardStep3WeighingView.as_view(), name="wizard_step3"),
    path("<int:report_id>/wizard/step-4/", WizardStep4EccentricityView.as_view(), name="wizard_step4"),
    path("<int:report_id>/wizard/step-5/", WizardStep5RepeatabilityView.as_view(), name="wizard_step5"),
    path("<int:report_id>/wizard/step-6/", WizardStep6DiscriminationView.as_view(), name="wizard_step6"),
    path("<int:report_id>/wizard/sensitivity/", WizardStepSensitivityView.as_view(), name="wizard_sensitivity"),
    path("<int:report_id>/wizard/step-7/", WizardStep7ReviewView.as_view(), name="wizard_step7"),
    path("<int:report_id>/wizard/preview/<str:step_kind>/", WizardPreviewView.as_view(), name="wizard_preview"),
    path("<int:report_id>/wizard/propose-loads/", WizardProposeLoadsView.as_view(), name="wizard_propose_loads"),
]
