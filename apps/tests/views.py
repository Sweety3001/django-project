"""7-step CBV wizard and live JSON OIML preview endpoints for NAWI test sessions."""

from __future__ import annotations

import json
from collections import defaultdict
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.forms import inlineformset_factory
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, UpdateView

from apps.core.models import Direction, VerdictStatus
from apps.core.permissions import (
    ReportCreateMixin,
    ReportEditMixin,
    TesterRequiredMixin,
    ensure_report_owner_or_admin,
)
from apps.core.views import FormFeedbackMixin
from apps.instruments.models import Instrument
from apps.reports.forms import TestReportForm
from apps.reports.models import TestReport, TestVerdict, ensure_report_verdicts
from apps.reports.views import get_submit_block_reason, sync_report_standards
from apps.standards.models import ReferenceStandard
from apps.tests.forms import (
    DiscriminationTestForm,
    EccentricityTestForm,
    RepeatabilityTestForm,
    SensitivityTestForm,
    TareTestForm,
    WeighingPerformanceTestForm,
    ZeroSettingTestForm,
)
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
from apps.tests.services import (
    evaluate_and_save_discrimination,
    evaluate_and_save_eccentricity,
    evaluate_and_save_repeatability,
    evaluate_and_save_sensitivity,
    evaluate_and_save_weighing,
    evaluate_and_save_zero_and_tare,
    format_decimal,
    get_oiml_indication_type,
    get_oiml_stage,
    preview_measurement_rows,
    update_overall_report_verdict,
)
from oiml.errors import compute_pre_rounding_indication
from oiml.evaluators import (
    DiscriminationCheckInput,
    EvaluationError,
    SensitivityCheckInput,
    compute_zero_and_tare_limits,
    evaluate_discrimination,
    evaluate_sensitivity,
)
from oiml.loads import propose_weighing_schedule
from oiml.mpe import VerificationStage, mpe


def _combine_verdicts(*statuses: str) -> str:
    if any(s == VerdictStatus.FAIL for s in statuses):
        return VerdictStatus.FAIL
    if any(s == VerdictStatus.INCOMPLETE for s in statuses):
        return VerdictStatus.INCOMPLETE
    if statuses and all(s == VerdictStatus.NA for s in statuses):
        return VerdictStatus.NA
    return VerdictStatus.PASS if statuses else VerdictStatus.INCOMPLETE


def _wizard_steps_meta(report: TestReport | None, current_step: int | str) -> list[dict]:
    steps: list[tuple[int | str, str, str]] = [
        (1, "1. Instrument & Conditions", "tests:wizard_step1_edit"),
        (2, "2. Zero & Tare", "tests:wizard_step2"),
        (3, "3. Weighing Performance", "tests:wizard_step3"),
        (4, "4. Eccentricity", "tests:wizard_step4"),
        (5, "5. Repeatability", "tests:wizard_step5"),
        (6, "6. Discrimination", "tests:wizard_step6"),
    ]
    if report is not None and report.instrument.indication_type == Instrument.IndicationType.NON_SELF:
        steps.append(("6b", "6b. Sensitivity", "tests:wizard_sensitivity"))
    steps.append((7, "7. Review & Submit", "tests:wizard_step7"))

    verdict_map: dict[str, str] = {}
    if report is not None:
        verdict_map = {v.test_code: v.status for v in report.verdicts.all()}

    items = []
    for num, label, url_name in steps:
        url = reverse(url_name, kwargs={"report_id": report.pk}) if report else None
        if report is None:
            status = VerdictStatus.INCOMPLETE
        elif num == 1:
            status = VerdictStatus.PASS
        elif num == 2:
            status = _combine_verdicts(
                verdict_map.get(TestVerdict.TestCode.ZERO_SETTING, VerdictStatus.INCOMPLETE),
                verdict_map.get(TestVerdict.TestCode.TARE, VerdictStatus.INCOMPLETE),
            )
        elif num == 3:
            status = verdict_map.get(TestVerdict.TestCode.WEIGHING, VerdictStatus.INCOMPLETE)
        elif num == 4:
            status = verdict_map.get(TestVerdict.TestCode.ECCENTRICITY, VerdictStatus.INCOMPLETE)
        elif num == 5:
            status = verdict_map.get(TestVerdict.TestCode.REPEATABILITY, VerdictStatus.INCOMPLETE)
        elif num == 6:
            status = verdict_map.get(TestVerdict.TestCode.DISCRIMINATION, VerdictStatus.INCOMPLETE)
        elif num == "6b":
            status = verdict_map.get(TestVerdict.TestCode.SENSITIVITY, VerdictStatus.INCOMPLETE)
        else:
            status = report.overall_verdict

        items.append(
            {
                "num": num,
                "label": label,
                "url": url,
                "active": num == current_step,
                "status": status,
                "is_complete": status in (VerdictStatus.PASS, VerdictStatus.NA),
            }
        )
    return items


class _EditableReportWizardMixin(TesterRequiredMixin):
    """Loads ``self.report`` and enforces Draft/Changes-Requested editability."""

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        if not request.user.is_authenticated or not self.has_permission():
            return self.handle_no_permission()
        self.report = get_object_or_404(
            TestReport.objects.select_related("instrument", "applicant", "organization"),
            pk=kwargs["report_id"],
        )
        ensure_report_owner_or_admin(request.user, self.report)
        if self.report.status not in (
            TestReport.WorkflowStatus.DRAFT,
            TestReport.WorkflowStatus.CHANGES_REQUESTED,
        ):
            raise PermissionDenied(f"Report in status '{self.report.status}' cannot be edited.")
        return super(TesterRequiredMixin, self).dispatch(request, *args, **kwargs)

    def _base_context(self, step_num: int) -> dict:
        return {
            "report": self.report,
            "instrument": self.report.instrument,
            "wizard_steps": _wizard_steps_meta(self.report, step_num),
            "current_step": step_num,
            "preview_url": reverse(
                "tests:wizard_preview",
                kwargs={"report_id": self.report.pk, "step_kind": self.step_kind},
            )
            if hasattr(self, "step_kind")
            else "",
        }


# ---------------------------------------------------------------------------
# Step 1: Instrument, Standards & Environmental Conditions
# ---------------------------------------------------------------------------


class WizardStep1CreateView(FormFeedbackMixin, ReportCreateMixin, CreateView):
    model = TestReport
    form_class = TestReportForm
    template_name = "tests/wizard_step1.html"
    success_message = "Test session created."

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["wizard_steps"] = _wizard_steps_meta(None, 1)
        ctx["current_step"] = 1
        ctx["standards_expiry_json"] = json.dumps(
            {
                str(s.pk): {"identifier": s.identifier, "expiry_date": s.expiry_date.isoformat()}
                for s in ReferenceStandard.objects.filter(is_active=True)
            }
        )
        return ctx

    def form_valid(self, form):
        with transaction.atomic():
            form.instance.tester = self.request.user
            form.instance.status = TestReport.WorkflowStatus.DRAFT
            self.object = form.save()
            sync_report_standards(self.object, form.cleaned_data.get("reference_standards", []))
        messages.success(self.request, self.success_message)
        return redirect("tests:wizard_step2", report_id=self.object.pk)


class WizardStep1UpdateView(FormFeedbackMixin, ReportEditMixin, UpdateView):
    model = TestReport
    form_class = TestReportForm
    pk_url_kwarg = "report_id"
    template_name = "tests/wizard_step1.html"
    success_message = "Session details updated."

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_initial(self):
        initial = super().get_initial()
        initial["reference_standards"] = self.object.reference_standards.all()
        return initial

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["report"] = self.object
        ctx["wizard_steps"] = _wizard_steps_meta(self.object, 1)
        ctx["current_step"] = 1
        ctx["standards_expiry_json"] = json.dumps(
            {
                str(s.pk): {"identifier": s.identifier, "expiry_date": s.expiry_date.isoformat()}
                for s in ReferenceStandard.objects.filter(is_active=True)
            }
        )
        return ctx

    def form_valid(self, form):
        with transaction.atomic():
            self.object = form.save()
            sync_report_standards(self.object, form.cleaned_data.get("reference_standards", []))
            ensure_report_verdicts(self.object, sync_applicability=True)
            update_overall_report_verdict(self.object)
        messages.success(self.request, self.success_message)
        return redirect("tests:wizard_step2", report_id=self.object.pk)


class InstrumentSummaryJsonView(TesterRequiredMixin, View):
    """Returns OIML parameters and Table 6 MPE band thresholds for Step 1 live preview."""

    permission_required = ("instruments.view_instrument",)

    def get(self, request: HttpRequest, instrument_id: int) -> JsonResponse:
        inst = get_object_or_404(Instrument, pk=instrument_id)
        mode = request.GET.get("evaluation_mode", "TYPE_EVAL")
        stage = VerificationStage.IN_SERVICE if mode == "IN_SERVICE" else VerificationStage.VERIFICATION
        mpe_min = mpe(inst.min_capacity, inst.e, inst.accuracy_class, stage)
        mpe_max = mpe(inst.max_capacity, inst.e, inst.accuracy_class, stage)
        return JsonResponse(
            {
                "id": inst.pk,
                "accuracy_class": inst.accuracy_class,
                "unit": inst.unit,
                "max_capacity": format_decimal(inst.max_capacity),
                "min_capacity": format_decimal(inst.min_capacity),
                "e": format_decimal(inst.e),
                "d": format_decimal(inst.d),
                "n": inst.n,
                "indication_type": inst.get_indication_type_display(),
                "mpe_at_min": format_decimal(mpe_min),
                "mpe_at_max": format_decimal(mpe_max),
            }
        )


# ---------------------------------------------------------------------------
# Step 2: Zero-Setting & Tare
# ---------------------------------------------------------------------------


class WizardStep2ZeroTareView(_EditableReportWizardMixin, View):
    permission_required = ("r76_tests.change_zerosettingtest",)
    step_kind = "zero_tare"
    template_name = "tests/wizard_step2_zero_tare.html"

    def _get_objects(self):
        zero_test, _ = ZeroSettingTest.objects.get_or_create(report=self.report)
        tare_test, _ = TareTest.objects.get_or_create(report=self.report)
        return zero_test, tare_test

    def _make_zero_formset(self, zero_test, data=None):
        has_rows = zero_test.rows.exists()
        initial = None if has_rows else [{"check_type": ZeroSettingRow.CheckType.ACCURACY, "preload_L": "0", "indication_I": "0"}]
        fs_cls = inlineformset_factory(
            ZeroSettingTest,
            ZeroSettingRow,
            fields=["check_type", "preload_L", "indication_I", "delta_L"],
            extra=0 if has_rows else len(initial),
            can_delete=True,
        )
        return fs_cls(data, instance=zero_test, prefix="zero", initial=initial)

    def _make_tare_formset(self, tare_test, data=None):
        fs_cls = inlineformset_factory(
            TareTest,
            TareLoadRow,
            fields=["tare_value_T", "direction", "step_order", "load_L", "indication_I", "delta_L"],
            extra=0,
            can_delete=True,
        )
        return fs_cls(data, instance=tare_test, prefix="tare")

    def get(self, request: HttpRequest, report_id: int) -> HttpResponse:
        zero_test, tare_test = self._get_objects()
        ctx = self._base_context(2)
        ctx.update(
            {
                "zero_form": ZeroSettingTestForm(instance=zero_test, prefix="zero_hdr"),
                "zero_formset": self._make_zero_formset(zero_test),
                "tare_form": TareTestForm(instance=tare_test, prefix="tare_hdr"),
                "tare_formset": self._make_tare_formset(tare_test),
                "zero_test": zero_test,
                "tare_test": tare_test,
            }
        )
        return render(request, self.template_name, ctx)

    def post(self, request: HttpRequest, report_id: int) -> HttpResponse:
        zero_test, tare_test = self._get_objects()
        zero_form = ZeroSettingTestForm(request.POST, instance=zero_test, prefix="zero_hdr")
        zero_formset = self._make_zero_formset(zero_test, data=request.POST)
        tare_form = TareTestForm(request.POST, instance=tare_test, prefix="tare_hdr")
        tare_formset = self._make_tare_formset(tare_test, data=request.POST)

        if all(f.is_valid() for f in (zero_form, zero_formset, tare_form, tare_formset)):
            with transaction.atomic():
                zero_form.save()
                zero_formset.save()
                tare_form.save()
                tare_formset.save()
                tare_setting_input = None
                if tare_form.cleaned_data.get("tare_setting_load_T") is not None:
                    tare_setting_input = {
                        "tare_load_T": tare_form.cleaned_data["tare_setting_load_T"],
                        "indication_I": tare_form.cleaned_data.get("tare_setting_indication_I") or Decimal("0"),
                        "delta_L": tare_form.cleaned_data.get("tare_setting_delta_L"),
                    }
                evaluate_and_save_zero_and_tare(self.report, zero_test, tare_test, tare_setting_input)

            action = request.POST.get("action")
            messages.success(request, "Zero & tare results saved.")
            if action == "prev":
                return redirect("tests:wizard_step1_edit", report_id=self.report.pk)
            if action == "save_stay":
                return redirect("tests:wizard_step2", report_id=self.report.pk)
            return redirect("tests:wizard_step3", report_id=self.report.pk)

        messages.error(request, "Please fix the highlighted fields.")
        ctx = self._base_context(2)
        ctx.update(
            {
                "zero_form": zero_form,
                "zero_formset": zero_formset,
                "tare_form": tare_form,
                "tare_formset": tare_formset,
                "zero_test": zero_test,
                "tare_test": tare_test,
            }
        )
        return render(request, self.template_name, ctx)


# ---------------------------------------------------------------------------
# Step 3: Weighing Performance (Dynamic Formset)
# ---------------------------------------------------------------------------


class WizardStep3WeighingView(_EditableReportWizardMixin, View):
    permission_required = ("r76_tests.change_weighingperformancetest",)
    step_kind = "weighing"
    template_name = "tests/wizard_step3_weighing.html"

    def _default_initial_rows(self) -> list[dict]:
        inst = self.report.instrument
        sched = propose_weighing_schedule(
            max_capacity=inst.max_capacity,
            min_capacity=inst.min_capacity,
            e=inst.e,
            accuracy_class=inst.accuracy_class,
            num_steps=10,
        )
        return [
            {
                "step_order": row.step_order,
                "direction": row.direction,
                "load_L": format_decimal(row.load_L),
            }
            for row in sched
        ]

    def _make_formset(self, weighing_test, data=None):
        has_rows = weighing_test.rows.exists()
        initial = None if has_rows else self._default_initial_rows()
        fs_cls = inlineformset_factory(
            WeighingPerformanceTest,
            WeighingLoadRow,
            fields=["step_order", "direction", "load_L", "indication_I", "delta_L"],
            extra=0 if has_rows else len(initial),
            can_delete=True,
        )
        return fs_cls(data, instance=weighing_test, prefix="weighing", initial=initial)

    def get(self, request: HttpRequest, report_id: int) -> HttpResponse:
        weighing_test, _ = WeighingPerformanceTest.objects.get_or_create(report=self.report)
        inst = self.report.instrument
        sched = propose_weighing_schedule(
            max_capacity=inst.max_capacity,
            min_capacity=inst.min_capacity,
            e=inst.e,
            accuracy_class=inst.accuracy_class,
            num_steps=10,
        )
        load_labels = {format_decimal(r.load_L): r.label for r in sched}
        ctx = self._base_context(3)
        ctx.update(
            {
                "form": WeighingPerformanceTestForm(instance=weighing_test, prefix="hdr"),
                "formset": self._make_formset(weighing_test),
                "weighing_test": weighing_test,
                "propose_url": reverse("tests:wizard_propose_loads", kwargs={"report_id": self.report.pk}),
                "load_labels_json": json.dumps(load_labels),
            }
        )
        return render(request, self.template_name, ctx)

    def post(self, request: HttpRequest, report_id: int) -> HttpResponse:
        weighing_test, _ = WeighingPerformanceTest.objects.get_or_create(report=self.report)
        form = WeighingPerformanceTestForm(request.POST, instance=weighing_test, prefix="hdr")
        formset = self._make_formset(weighing_test, data=request.POST)

        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                form.save()
                formset.save()
                evaluate_and_save_weighing(self.report, weighing_test)
            action = request.POST.get("action")
            messages.success(request, "Weighing results saved.")
            if action == "prev":
                return redirect("tests:wizard_step2", report_id=self.report.pk)
            if action == "save_stay":
                return redirect("tests:wizard_step3", report_id=self.report.pk)
            return redirect("tests:wizard_step4", report_id=self.report.pk)

        messages.error(request, "Please fix the highlighted fields.")
        ctx = self._base_context(3)
        ctx.update({"form": form, "formset": formset, "weighing_test": weighing_test})
        return render(request, self.template_name, ctx)


# ---------------------------------------------------------------------------
# Step 4: Eccentricity
# ---------------------------------------------------------------------------


class WizardStep4EccentricityView(_EditableReportWizardMixin, View):
    permission_required = ("r76_tests.change_eccentricitytest",)
    step_kind = "eccentricity"
    template_name = "tests/wizard_step4_eccentricity.html"

    def _get_or_create_test(self) -> EccentricityTest:
        inst = self.report.instrument
        recommended = (inst.max_capacity / Decimal("3")).quantize(inst.e)
        if recommended <= 0:
            recommended = inst.min_capacity
        obj, _ = EccentricityTest.objects.get_or_create(
            report=self.report,
            defaults={"test_load_L": recommended},
        )
        return obj

    def _make_formset(self, ecc_test: EccentricityTest, data=None):
        has_rows = ecc_test.rows.exists()
        if has_rows:
            initial = None
        else:
            n_pos = max(4, self.report.instrument.support_points_count)
            initial = [
                {
                    "position_code": "CENTER",
                    "position_label": "Center",
                    "load_L": str(ecc_test.test_load_L),
                }
            ] + [
                {
                    "position_code": f"POS_{i}",
                    "position_label": f"Position {i}",
                    "load_L": str(ecc_test.test_load_L),
                }
                for i in range(1, n_pos + 1)
            ]
        fs_cls = inlineformset_factory(
            EccentricityTest,
            EccentricityRow,
            fields=["position_code", "position_label", "load_L", "indication_I", "delta_L"],
            extra=0 if has_rows else len(initial),
            can_delete=True,
        )
        return fs_cls(data, instance=ecc_test, prefix="ecc", initial=initial)

    def get(self, request: HttpRequest, report_id: int) -> HttpResponse:
        ecc_test = self._get_or_create_test()
        ctx = self._base_context(4)
        ctx.update(
            {
                "form": EccentricityTestForm(instance=ecc_test, prefix="hdr"),
                "formset": self._make_formset(ecc_test),
                "ecc_test": ecc_test,
                "recommended_load": (self.report.instrument.max_capacity / Decimal("3")).quantize(
                    self.report.instrument.e
                ),
            }
        )
        return render(request, self.template_name, ctx)

    def post(self, request: HttpRequest, report_id: int) -> HttpResponse:
        ecc_test = self._get_or_create_test()
        form = EccentricityTestForm(request.POST, instance=ecc_test, prefix="hdr")
        formset = self._make_formset(ecc_test, data=request.POST)

        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                form.save()
                formset.save()
                evaluate_and_save_eccentricity(self.report, ecc_test)
            action = request.POST.get("action")
            messages.success(request, "Eccentricity results saved.")
            if action == "prev":
                return redirect("tests:wizard_step3", report_id=self.report.pk)
            if action == "save_stay":
                return redirect("tests:wizard_step4", report_id=self.report.pk)
            return redirect("tests:wizard_step5", report_id=self.report.pk)

        messages.error(request, "Please fix the highlighted fields.")
        ctx = self._base_context(4)
        ctx.update({"form": form, "formset": formset, "ecc_test": ecc_test})
        return render(request, self.template_name, ctx)


# ---------------------------------------------------------------------------
# Step 5: Repeatability
# ---------------------------------------------------------------------------


class WizardStep5RepeatabilityView(_EditableReportWizardMixin, View):
    permission_required = ("r76_tests.change_repeatabilitytest",)
    step_kind = "repeatability"
    template_name = "tests/wizard_step5_repeatability.html"

    def _required_repeats(self) -> int:
        inst = self.report.instrument
        if self.report.evaluation_mode == "TYPE_EVAL":
            return 10
        return 6 if inst.accuracy_class in ("I", "II") else 3

    def _make_formset(self, rep_test: RepeatabilityTest, data=None):
        has_rows = rep_test.rows.exists()
        if has_rows:
            initial = None
        else:
            inst = self.report.instrument
            n_rep = self._required_repeats()
            half_load = (inst.max_capacity * Decimal("0.5")).quantize(inst.e)
            high_load = (inst.max_capacity * Decimal("0.8")).quantize(inst.e)
            initial = [
                {"series_label": "SERIES_50_PCT", "run_number": i, "load_L": str(half_load), "zero_error_E0": "0"}
                for i in range(1, n_rep + 1)
            ] + [
                {"series_label": "SERIES_HIGH", "run_number": i, "load_L": str(high_load), "zero_error_E0": "0"}
                for i in range(1, n_rep + 1)
            ]
        fs_cls = inlineformset_factory(
            RepeatabilityTest,
            RepeatabilityRow,
            fields=["series_label", "run_number", "load_L", "indication_I", "delta_L", "zero_error_E0"],
            extra=0 if has_rows else len(initial),
            can_delete=True,
        )
        return fs_cls(data, instance=rep_test, prefix="rep", initial=initial)

    def get(self, request: HttpRequest, report_id: int) -> HttpResponse:
        rep_test, _ = RepeatabilityTest.objects.get_or_create(report=self.report)
        ctx = self._base_context(5)
        ctx.update(
            {
                "form": RepeatabilityTestForm(instance=rep_test, prefix="hdr"),
                "formset": self._make_formset(rep_test),
                "rep_test": rep_test,
                "required_repeats": self._required_repeats(),
            }
        )
        return render(request, self.template_name, ctx)

    def post(self, request: HttpRequest, report_id: int) -> HttpResponse:
        rep_test, _ = RepeatabilityTest.objects.get_or_create(report=self.report)
        form = RepeatabilityTestForm(request.POST, instance=rep_test, prefix="hdr")
        formset = self._make_formset(rep_test, data=request.POST)

        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                formset.save()
                evaluate_and_save_repeatability(self.report, rep_test)
            action = request.POST.get("action")
            messages.success(request, "Repeatability results saved.")
            if action == "prev":
                return redirect("tests:wizard_step4", report_id=self.report.pk)
            if action == "save_stay":
                return redirect("tests:wizard_step5", report_id=self.report.pk)
            return redirect("tests:wizard_step6", report_id=self.report.pk)

        messages.error(request, "Please fix the highlighted fields.")
        ctx = self._base_context(5)
        ctx.update(
            {
                "form": form,
                "formset": formset,
                "rep_test": rep_test,
                "required_repeats": self._required_repeats(),
            }
        )
        return render(request, self.template_name, ctx)


# ---------------------------------------------------------------------------
# Step 6: Discrimination
# ---------------------------------------------------------------------------


class WizardStep6DiscriminationView(_EditableReportWizardMixin, View):
    permission_required = ("r76_tests.change_discriminationtest",)
    step_kind = "discrimination"
    template_name = "tests/wizard_step6_discrimination.html"

    def _make_formset(self, disc_test: DiscriminationTest, data=None):
        has_rows = disc_test.rows.exists()
        if has_rows:
            initial = None
        else:
            inst = self.report.instrument
            stage = get_oiml_stage(self.report)
            base_loads = [
                inst.min_capacity,
                (inst.max_capacity * Decimal("0.5")).quantize(inst.e),
                inst.max_capacity,
            ]
            initial = []
            for bl in base_loads:
                if inst.indication_type == Instrument.IndicationType.DIGITAL:
                    extra = Decimal("1.4") * inst.d
                elif inst.indication_type == Instrument.IndicationType.ANALOGUE:
                    extra = mpe(bl, inst.e, inst.accuracy_class, stage)
                else:
                    extra = Decimal("0.4") * mpe(bl, inst.e, inst.accuracy_class, stage)
                initial.append({"base_load_L": str(bl), "extra_load_added": str(extra)})
        fs_cls = inlineformset_factory(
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
            extra=0 if has_rows else len(initial),
            can_delete=True,
        )
        return fs_cls(data, instance=disc_test, prefix="disc", initial=initial)

    def get(self, request: HttpRequest, report_id: int) -> HttpResponse:
        disc_test, _ = DiscriminationTest.objects.get_or_create(report=self.report)
        ctx = self._base_context(6)
        ctx.update(
            {
                "form": DiscriminationTestForm(instance=disc_test, prefix="hdr"),
                "formset": self._make_formset(disc_test),
                "disc_test": disc_test,
                "indication_type": get_oiml_indication_type(self.report.instrument),
            }
        )
        return render(request, self.template_name, ctx)

    def post(self, request: HttpRequest, report_id: int) -> HttpResponse:
        disc_test, _ = DiscriminationTest.objects.get_or_create(report=self.report)
        form = DiscriminationTestForm(request.POST, instance=disc_test, prefix="hdr")
        formset = self._make_formset(disc_test, data=request.POST)

        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                formset.save()
                evaluate_and_save_discrimination(self.report, disc_test)
            messages.success(request, "Discrimination results saved.")
            action = request.POST.get("action")
            if action == "prev":
                return redirect("tests:wizard_step5", report_id=self.report.pk)
            if action == "save_stay":
                return redirect("tests:wizard_step6", report_id=self.report.pk)
            if self.report.instrument.indication_type == Instrument.IndicationType.NON_SELF:
                return redirect("tests:wizard_sensitivity", report_id=self.report.pk)
            return redirect("tests:wizard_step7", report_id=self.report.pk)

        messages.error(request, "Please fix the highlighted fields.")
        ctx = self._base_context(6)
        ctx.update(
            {
                "form": form,
                "formset": formset,
                "disc_test": disc_test,
                "indication_type": get_oiml_indication_type(self.report.instrument),
            }
        )
        return render(request, self.template_name, ctx)


# ---------------------------------------------------------------------------
# Step 6b: Sensitivity (Clause 6.1, A.4.9 — Non-self-indicating only)
# ---------------------------------------------------------------------------


class WizardStepSensitivityView(_EditableReportWizardMixin, View):
    permission_required = ("r76_tests.change_sensitivitytest",)
    step_kind = "sensitivity"
    template_name = "tests/wizard_sensitivity.html"

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        resp = super().dispatch(request, *args, **kwargs)
        if getattr(self, "report", None) is not None and (
            self.report.instrument.indication_type != Instrument.IndicationType.NON_SELF
        ):
            raise PermissionDenied("Sensitivity test applies only to non-self-indicating instruments.")
        return resp

    def _make_formset(self, sens_test: SensitivityTest, data=None):
        has_rows = sens_test.rows.exists()
        initial = []
        if not has_rows:
            inst = self.report.instrument
            stage = get_oiml_stage(self.report)
            for bl in (Decimal("0"), inst.max_capacity):
                extra_mpe = mpe(bl, inst.e, inst.accuracy_class, stage)
                initial.append(
                    {
                        "base_load_L": format_decimal(bl),
                        "extra_load_mpe": format_decimal(extra_mpe),
                        "min_required_mm": "2.0",
                    }
                )
        fs_cls = inlineformset_factory(
            SensitivityTest,
            SensitivityRow,
            fields=[
                "base_load_L",
                "extra_load_mpe",
                "midpoint_before_mm",
                "midpoint_after_mm",
                "min_required_mm",
            ],
            extra=0 if has_rows else len(initial),
            can_delete=True,
        )
        return fs_cls(data, instance=sens_test, prefix="sens", initial=initial)

    def get(self, request: HttpRequest, report_id: int) -> HttpResponse:
        sens_test, _ = SensitivityTest.objects.get_or_create(report=self.report)
        ctx = self._base_context("6b")
        ctx.update(
            {
                "form": SensitivityTestForm(instance=sens_test, prefix="hdr"),
                "formset": self._make_formset(sens_test),
                "sens_test": sens_test,
            }
        )
        return render(request, self.template_name, ctx)

    def post(self, request: HttpRequest, report_id: int) -> HttpResponse:
        sens_test, _ = SensitivityTest.objects.get_or_create(report=self.report)
        form = SensitivityTestForm(request.POST, instance=sens_test, prefix="hdr")
        formset = self._make_formset(sens_test, data=request.POST)

        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                formset.save()
                evaluate_and_save_sensitivity(self.report, sens_test)
            messages.success(request, "Sensitivity results saved.")
            action = request.POST.get("action")
            if action == "prev":
                return redirect("tests:wizard_step6", report_id=self.report.pk)
            if action == "save_stay":
                return redirect("tests:wizard_sensitivity", report_id=self.report.pk)
            return redirect("tests:wizard_step7", report_id=self.report.pk)

        messages.error(request, "Please fix the highlighted fields.")
        ctx = self._base_context("6b")
        ctx.update(
            {
                "form": form,
                "formset": formset,
                "sens_test": sens_test,
            }
        )
        return render(request, self.template_name, ctx)


# ---------------------------------------------------------------------------
# Step 7: Review & Submit
# ---------------------------------------------------------------------------


class WizardStep7ReviewView(_EditableReportWizardMixin, View):
    permission_required = ("reports.view_testreport",)
    template_name = "tests/wizard_step7_review.html"

    def get(self, request: HttpRequest, report_id: int) -> HttpResponse:
        update_overall_report_verdict(self.report)
        ctx = self._base_context(7)
        verdicts = list(self.report.verdicts.all().order_by("test_code"))
        standard_links = list(self.report.standard_links.select_related("reference_standard"))
        expired_standards = [
            link for link in standard_links if link.expiry_date_snapshot < self.report.test_start_date
        ]
        ctx.update(
            {
                "verdicts": verdicts,
                "incomplete_verdicts": [
                    v for v in verdicts if v.is_applicable and v.status == VerdictStatus.INCOMPLETE
                ],
                "failed_verdicts": [
                    v for v in verdicts if v.is_applicable and v.status == VerdictStatus.FAIL
                ],
                "passed_verdicts": [
                    v for v in verdicts if v.is_applicable and v.status == VerdictStatus.PASS
                ],
                "na_verdicts": [v for v in verdicts if not v.is_applicable or v.status == VerdictStatus.NA],
                "standard_links": standard_links,
                "expired_standards": expired_standards,
                "zero_test": getattr(self.report, "zero_setting_test", None),
                "tare_test": getattr(self.report, "tare_test", None),
                "weighing_test": getattr(self.report, "weighing_test", None),
                "ecc_test": getattr(self.report, "eccentricity_test", None),
                "rep_test": getattr(self.report, "repeatability_test", None),
                "disc_test": getattr(self.report, "discrimination_test", None),
                "sens_test": getattr(self.report, "sensitivity_test", None),
                "is_non_self": self.report.instrument.indication_type == Instrument.IndicationType.NON_SELF,
            }
        )
        return render(request, self.template_name, ctx)

    def post(self, request: HttpRequest, report_id: int) -> HttpResponse:
        if not request.user.has_perm("reports.submit_testreport"):
            raise PermissionDenied("Missing submit_testreport permission.")
        block_reason = get_submit_block_reason(self.report)
        if block_reason:
            messages.error(request, block_reason)
            return redirect("tests:wizard_step7", report_id=self.report.pk)
        self.report.status = TestReport.WorkflowStatus.SUBMITTED
        self.report.submitted_at = timezone.now()
        self.report.save(update_fields=["status", "submitted_at", "updated_at"])
        messages.success(request, "Session submitted for review.")
        return redirect("reports:detail", pk=self.report.pk)


# ---------------------------------------------------------------------------
# Live OIML Calculation JSON Preview Endpoint (No DB mutation)
# ---------------------------------------------------------------------------


class WizardPreviewView(TesterRequiredMixin, View):
    """Computes live errors, MPE, spread, and pass/fail via oiml/ for Steps 2-6."""

    permission_required = ("reports.change_testreport",)

    def post(self, request: HttpRequest, report_id: int, step_kind: str) -> JsonResponse:
        report = get_object_or_404(TestReport.objects.select_related("instrument"), pk=report_id)
        ensure_report_owner_or_admin(request.user, report)
        if report.is_locked:
            raise PermissionDenied("Approved or archived reports cannot be modified.")
        inst = report.instrument
        stage = get_oiml_stage(report)

        try:
            payload = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON payload."}, status=400)

        rows = payload.get("rows", [])

        if step_kind in ("weighing", "eccentricity"):
            default_e0 = Decimal(str(payload.get("initial_zero_E0") or "0"))
            return JsonResponse(preview_measurement_rows(inst, stage, rows, default_zero_E0=default_e0))

        if step_kind == "zero_tare":
            limit, tare_limit = compute_zero_and_tare_limits(
                inst.e,
                inst.d,
                is_mechanical_digital=inst.is_mechanical_digital,
            )
            zero_out = []
            for idx, r in enumerate(payload.get("zero_rows", [])):
                ind = r.get("indication_I")
                if ind in (None, ""):
                    zero_out.append({"index": idx, "status": "EMPTY"})
                    continue
                preload = Decimal(str(r.get("preload_L") or "0"))
                dl = r.get("delta_L")
                p0 = (
                    compute_pre_rounding_indication(str(ind), inst.d, str(dl))
                    if dl not in (None, "")
                    else Decimal(str(ind))
                )
                e0 = p0 - preload
                ok = abs(e0) <= limit
                zero_out.append(
                    {
                        "index": idx,
                        "zero_error_E0": format_decimal(e0),
                        "limit": format_decimal(limit),
                        "is_pass": ok,
                        "status": "PASS" if ok else "FAIL",
                    }
                )
            tare_preview = preview_measurement_rows(inst, stage, payload.get("tare_rows", []))
            return JsonResponse(
                {
                    "zero_rows": zero_out,
                    "tare_rows": tare_preview["rows"],
                    "limit": format_decimal(limit),
                    "tare_limit": format_decimal(tare_limit),
                }
            )

        if step_kind == "repeatability":
            preview = preview_measurement_rows(inst, stage, rows)
            series_groups = defaultdict(list)
            for idx, r in enumerate(rows):
                comp = preview["rows"][idx]
                if comp.get("status") in ("PASS", "FAIL"):
                    series_groups[r.get("series_label", "DEFAULT")].append(Decimal(comp["pre_rounding_P"]))
            series_summary = {}
            for label, p_vals in series_groups.items():
                spread = max(p_vals) - min(p_vals)
                sample_load = next(
                    (
                        Decimal(str(r["load_L"]))
                        for r in rows
                        if r.get("series_label", "DEFAULT") == label and r.get("load_L") not in (None, "")
                    ),
                    inst.min_capacity,
                )
                mpe_val = mpe(sample_load, inst.e, inst.accuracy_class, stage)
                series_summary[label] = {
                    "spread": format_decimal(spread),
                    "mpe_used": format_decimal(mpe_val),
                    "is_pass": spread <= mpe_val,
                }
            return JsonResponse({"rows": preview["rows"], "series": series_summary})

        if step_kind == "discrimination":
            ind_type = get_oiml_indication_type(inst)
            out = []
            for idx, r in enumerate(rows):
                bl = r.get("base_load_L")
                extra = r.get("extra_load_added")
                if bl in (None, "") or extra in (None, ""):
                    out.append({"index": idx, "status": "EMPTY"})
                    continue
                try:
                    res = evaluate_discrimination(
                        checks=[
                            DiscriminationCheckInput(
                                base_load_L=str(bl),
                                extra_load_added=str(extra),
                                indication_before_I=r.get("indication_before_I"),
                                indication_after_I=r.get("indication_after_I"),
                                displacement_mm=r.get("displacement_mm"),
                                full_mpe_displacement_mm=r.get("full_mpe_displacement_mm"),
                            )
                        ],
                        indication_type=ind_type,
                        e=inst.e,
                        d=inst.d,
                        accuracy_class=inst.accuracy_class,
                        stage=stage,
                        min_checks=1,
                    )
                    chk = res.check_results[0]
                    out.append(
                        {
                            "index": idx,
                            "observed_change": format_decimal(chk.observed_change),
                            "mpe_limit": format_decimal(chk.mpe_at_load),
                            "is_pass": chk.is_pass,
                            "status": "PASS" if chk.is_pass else "FAIL",
                        }
                    )
                except EvaluationError as exc:
                    out.append({"index": idx, "status": "ERROR", "error": str(exc)})
            return JsonResponse({"rows": out})

        if step_kind == "sensitivity":
            out = []
            for idx, r in enumerate(rows):
                bl = r.get("base_load_L")
                extra = r.get("extra_load_mpe")
                b_mm = r.get("midpoint_before_mm")
                a_mm = r.get("midpoint_after_mm")
                m_mm = r.get("min_required_mm")
                if any(v in (None, "") for v in (bl, extra, b_mm, a_mm, m_mm)):
                    out.append({"index": idx, "status": "EMPTY"})
                    continue
                try:
                    res = evaluate_sensitivity(
                        checks=[
                            SensitivityCheckInput(
                                base_load_L=str(bl),
                                extra_load_added=str(extra),
                                midpoint_before_mm=str(b_mm),
                                midpoint_after_mm=str(a_mm),
                                min_required_displacement_mm=str(m_mm),
                            )
                        ],
                        e=inst.e,
                        accuracy_class=inst.accuracy_class,
                        stage=stage,
                        strict=False,
                    )
                    chk = res.check_results[0]
                    out.append(
                        {
                            "index": idx,
                            "displacement_mm": format_decimal(chk.displacement_mm),
                            "mpe_limit": format_decimal(chk.mpe_at_load),
                            "is_pass": chk.is_pass,
                            "status": "PASS" if chk.is_pass else "FAIL",
                        }
                    )
                except EvaluationError as exc:
                    out.append({"index": idx, "status": "ERROR", "error": str(exc)})
            return JsonResponse({"rows": out})

        return JsonResponse({"error": f"Unknown step_kind: {step_kind}"}, status=400)


class WizardProposeLoadsView(TesterRequiredMixin, View):
    """Returns proposed OIML R 76-1 weighing load schedule JSON for a report's instrument."""

    permission_required = ("reports.change_testreport",)

    def get(self, request: HttpRequest, report_id: int) -> JsonResponse:
        report = get_object_or_404(TestReport.objects.select_related("instrument"), pk=report_id)
        ensure_report_owner_or_admin(request.user, report)
        inst = report.instrument
        try:
            num_steps = max(2, min(50, int(request.GET.get("steps", "10"))))
        except ValueError:
            num_steps = 10
        include_desc = request.GET.get("desc", "1") != "0"

        sched = propose_weighing_schedule(
            max_capacity=inst.max_capacity,
            min_capacity=inst.min_capacity,
            e=inst.e,
            accuracy_class=inst.accuracy_class,
            num_steps=num_steps,
            include_descending=include_desc,
        )
        return JsonResponse(
            {
                "instrument": str(inst),
                "num_steps": num_steps,
                "rows": [
                    {
                        "step_order": r.step_order,
                        "direction": r.direction,
                        "load_L": format_decimal(r.load_L),
                        "label": r.label,
                    }
                    for r in sched
                ],
            }
        )
