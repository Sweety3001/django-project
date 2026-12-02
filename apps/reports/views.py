"""Role-protected TestReport views and workflow transitions."""

from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.accounts.models import UserProfile
from apps.accounts.roles import user_has_role
from apps.core.models import VerdictStatus
from apps.core.permissions import (
    ReportApproveMixin,
    ReportCreateMixin,
    ReportEditMixin,
    ReportRejectMixin,
    ReportSubmitMixin,
    RolePermissionMixin,
)
from apps.core.views import FormFeedbackMixin
from apps.reports.forms import TestReportForm
from apps.reports.models import ReportReferenceStandard, TestReport, ensure_report_verdicts
from apps.reports.pdf import _conformity_statement, approve_and_seal_report
from apps.tests.services import update_overall_report_verdict


def sync_report_standards(report: TestReport, standards) -> None:
    """Synchronize ReportReferenceStandard links with point-in-time certificate snapshots."""
    selected_ids = {s.pk for s in standards}
    report.standard_links.exclude(reference_standard_id__in=selected_ids).delete()
    for std in standards:
        ReportReferenceStandard.objects.update_or_create(
            report=report,
            reference_standard=std,
            defaults={
                "certificate_no_snapshot": std.certificate_no,
                "expiry_date_snapshot": std.expiry_date,
            },
        )


class ReportListView(RolePermissionMixin, ListView):
    model = TestReport
    template_name = "reports/report_list.html"
    context_object_name = "reports"
    permission_required = ("reports.view_testreport",)
    paginate_by = 20

    _ALLOWED_SORTS = {
        "report_no": "report_no",
        "-report_no": "-report_no",
        "test_start_date": "test_start_date",
        "-test_start_date": "-test_start_date",
        "applicant": "applicant__name",
        "-applicant": "-applicant__name",
        "tester": "tester__username",
        "-tester": "-tester__username",
        "status": "status",
        "-status": "-status",
        "overall_verdict": "overall_verdict",
        "-overall_verdict": "-overall_verdict",
    }

    def get_queryset(self):
        from django.db.models import Q
        from apps.core.models import EvaluationMode, VerdictStatus

        qs = TestReport.objects.select_related("instrument", "applicant", "tester", "reviewer")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(report_no__icontains=q)
                | Q(instrument__serial_no__icontains=q)
                | Q(applicant__name__icontains=q)
            )
        status = (self.request.GET.get("status") or "").strip()
        if status in TestReport.WorkflowStatus.values:
            qs = qs.filter(status=status)
        verdict = (self.request.GET.get("verdict") or "").strip()
        if verdict in VerdictStatus.values:
            qs = qs.filter(overall_verdict=verdict)
        mode = (self.request.GET.get("evaluation_mode") or "").strip()
        if mode in EvaluationMode.values:
            qs = qs.filter(evaluation_mode=mode)

        shortcut = (self.request.GET.get("shortcut") or "").strip()
        if shortcut == "needs_review" and self.request.user.has_perm("reports.approve_testreport"):
            qs = qs.filter(status=TestReport.WorkflowStatus.SUBMITTED).exclude(tester=self.request.user)
        elif shortcut == "my_drafts" and self.request.user.has_perm("reports.add_testreport"):
            qs = qs.filter(
                tester=self.request.user,
                status__in=[TestReport.WorkflowStatus.DRAFT, TestReport.WorkflowStatus.CHANGES_REQUESTED],
            )

        sort_key = (self.request.GET.get("sort") or "-test_start_date").strip()
        order_field = self._ALLOWED_SORTS.get(sort_key, "-test_start_date")
        return qs.order_by(order_field, "-id")

    def get_context_data(self, **kwargs):
        from django.db.models import Count, Q
        from apps.core.models import EvaluationMode, VerdictStatus

        ctx = super().get_context_data(**kwargs)
        counts = TestReport.objects.aggregate(
            total=Count("id"),
            draft=Count("id", filter=Q(status=TestReport.WorkflowStatus.DRAFT)),
            submitted=Count("id", filter=Q(status=TestReport.WorkflowStatus.SUBMITTED)),
            approved=Count("id", filter=Q(status=TestReport.WorkflowStatus.APPROVED)),
            failed=Count("id", filter=Q(overall_verdict=VerdictStatus.FAIL)),
        )
        q_params = self.request.GET.copy()
        q_params.pop("page", None)
        sort_params = q_params.copy()
        sort_params.pop("sort", None)

        current_sort = (self.request.GET.get("sort") or "-test_start_date").strip()
        if current_sort not in self._ALLOWED_SORTS:
            current_sort = "-test_start_date"

        ctx["page_title"] = "Test Reports"
        ctx["page_subtitle"] = "OIML R 76-2 Non-Automatic Weighing Instrument Reports"
        ctx["summary_counts"] = counts
        ctx["status_choices"] = TestReport.WorkflowStatus.choices
        ctx["verdict_choices"] = VerdictStatus.choices
        ctx["mode_choices"] = EvaluationMode.choices
        ctx["current_q"] = (self.request.GET.get("q") or "").strip()
        ctx["current_status"] = (self.request.GET.get("status") or "").strip()
        ctx["current_verdict"] = (self.request.GET.get("verdict") or "").strip()
        ctx["current_mode"] = (self.request.GET.get("evaluation_mode") or "").strip()
        ctx["current_shortcut"] = (self.request.GET.get("shortcut") or "").strip()
        ctx["needs_review_count"] = (
            TestReport.objects.filter(status=TestReport.WorkflowStatus.SUBMITTED)
            .exclude(tester=self.request.user)
            .count()
            if self.request.user.has_perm("reports.approve_testreport")
            else 0
        )
        ctx["my_drafts_count"] = (
            TestReport.objects.filter(
                tester=self.request.user,
                status__in=[TestReport.WorkflowStatus.DRAFT, TestReport.WorkflowStatus.CHANGES_REQUESTED],
            ).count()
            if self.request.user.has_perm("reports.add_testreport")
            else 0
        )
        ctx["current_sort"] = current_sort
        ctx["has_active_filters"] = any(
            [
                ctx["current_q"],
                ctx["current_status"],
                ctx["current_verdict"],
                ctx["current_mode"],
                ctx["current_shortcut"],
            ]
        )
        ctx["page_querystring"] = q_params.urlencode()
        ctx["sort_querystring"] = sort_params.urlencode()
        return ctx


class ReportDetailView(RolePermissionMixin, DetailView):
    model = TestReport
    template_name = "reports/report_detail.html"
    context_object_name = "report"
    permission_required = ("reports.view_testreport",)

    def get_queryset(self):
        return TestReport.objects.select_related(
            "organization",
            "applicant",
            "manufacturer",
            "instrument",
            "tester",
            "reviewer",
        ).prefetch_related(
            "standard_links__reference_standard",
            "verdicts",
            "instrument__ranges",
            "zero_setting_test__rows",
            "tare_test__rows",
            "weighing_test__rows",
            "eccentricity_test__rows",
            "repeatability_test__rows",
            "discrimination_test__rows",
            "sensitivity_test__rows",
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        report = self.object
        ctx.update(
            {
                "verdicts": report.verdicts.all().order_by("test_code"),
                "standard_links": report.standard_links.select_related("reference_standard").order_by(
                    "reference_standard__identifier"
                ),
                "conformity_statement": _conformity_statement(report.overall_verdict),
                "zero_test": getattr(report, "zero_setting_test", None),
                "tare_test": getattr(report, "tare_test", None),
                "weighing_test": getattr(report, "weighing_test", None),
                "ecc_test": getattr(report, "eccentricity_test", None),
                "rep_test": getattr(report, "repeatability_test", None),
                "disc_test": getattr(report, "discrimination_test", None),
                "sens_test": getattr(report, "sensitivity_test", None),
                "can_edit_report": (
                    user_has_role(self.request.user, UserProfile.Role.ADMIN)
                    or report.tester_id == self.request.user.pk
                ),
            }
        )
        return ctx


class ReportCreateView(FormFeedbackMixin, ReportCreateMixin, CreateView):
    model = TestReport
    form_class = TestReportForm
    template_name = "reports/report_form.html"
    success_message = "Report created."

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.instance.tester = self.request.user
        form.instance.status = TestReport.WorkflowStatus.DRAFT
        response = super().form_valid(form)
        sync_report_standards(self.object, form.cleaned_data.get("reference_standards", []))
        return response

    def get_success_url(self):
        return reverse_lazy("reports:detail", kwargs={"pk": self.object.pk})


class ReportUpdateView(FormFeedbackMixin, ReportEditMixin, UpdateView):
    model = TestReport
    form_class = TestReportForm
    template_name = "reports/report_form.html"
    success_message = "Report updated."

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_initial(self):
        initial = super().get_initial()
        initial["reference_standards"] = self.object.reference_standards.all()
        return initial

    def form_valid(self, form):
        response = super().form_valid(form)
        sync_report_standards(self.object, form.cleaned_data.get("reference_standards", []))
        ensure_report_verdicts(self.object, sync_applicability=True)
        update_overall_report_verdict(self.object)
        return response

    def get_success_url(self):
        return reverse_lazy("reports:detail", kwargs={"pk": self.object.pk})


def get_submit_block_reason(report: TestReport) -> str | None:
    """Return a user-facing refusal message if ``report`` cannot be submitted yet."""
    verdict = update_overall_report_verdict(report)
    if verdict == VerdictStatus.FAIL:
        if not getattr(settings, "ALLOW_SUBMIT_FAILED_REPORT", True):
            return (
                "Cannot submit report: overall verdict is FAIL and submitting "
                "non-conforming reports is disabled."
            )
        return None
    if verdict != VerdictStatus.PASS:
        incomplete_labels = [
            v.get_test_code_display()
            for v in report.verdicts.filter(is_applicable=True, status=VerdictStatus.INCOMPLETE)
        ]
        detail = f" Incomplete tests: {', '.join(incomplete_labels)}." if incomplete_labels else ""
        return f"Cannot submit report: overall verdict is {verdict}.{detail}"
    return None


class ReportSubmitView(ReportSubmitMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk: int):
        report = get_object_or_404(TestReport, pk=pk)
        self.ensure_owner_or_admin(report)
        if report.status not in (
            TestReport.WorkflowStatus.DRAFT,
            TestReport.WorkflowStatus.CHANGES_REQUESTED,
        ):
            raise PermissionDenied("Only Draft or Changes-Requested reports can be submitted.")
        block_reason = get_submit_block_reason(report)
        if block_reason:
            messages.error(request, block_reason)
            return redirect("reports:detail", pk=report.pk)
        report.status = TestReport.WorkflowStatus.SUBMITTED
        report.submitted_at = timezone.now()
        report.save(update_fields=["status", "submitted_at", "updated_at"])
        messages.success(request, "Report submitted for review.")
        return redirect("reports:detail", pk=report.pk)


class ReportApproveView(ReportApproveMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk: int):
        report = get_object_or_404(TestReport, pk=pk)
        self.ensure_not_report_tester(report)
        if report.status != TestReport.WorkflowStatus.SUBMITTED:
            raise PermissionDenied("Only Submitted reports can be approved.")
        try:
            approve_and_seal_report(report, reviewer=request.user)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("reports:detail", pk=report.pk)
        messages.success(request, f"Report {report.report_no} approved, sealed (SHA-256), and PDF generated.")
        return redirect("reports:detail", pk=report.pk)


class ReportDownloadPdfView(RolePermissionMixin, View):
    permission_required = ("reports.view_testreport",)
    http_method_names = ["get"]

    def get(self, request, pk: int):
        report = get_object_or_404(TestReport, pk=pk)
        if not report.final_pdf:
            raise Http404("Approved PDF report is not available yet.")
        filename = f"{report.report_no.replace('/', '_')}_rev{report.revision}.pdf"
        return FileResponse(
            report.final_pdf.open("rb"),
            as_attachment=True,
            filename=filename,
            content_type="application/pdf",
        )


class ReportRejectView(ReportRejectMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk: int):
        report = get_object_or_404(TestReport, pk=pk)
        self.ensure_not_report_tester(report)
        if report.status != TestReport.WorkflowStatus.SUBMITTED:
            raise PermissionDenied("Only Submitted reports can be returned for revision.")
        report.status = TestReport.WorkflowStatus.CHANGES_REQUESTED
        report.reviewer = request.user
        report.review_comments = request.POST.get("review_comments", "")
        report.save(update_fields=["status", "reviewer", "review_comments", "updated_at"])
        messages.warning(request, "Report returned for revision.")
        return redirect("reports:detail", pk=report.pk)


class ReportHistoryView(RolePermissionMixin, View):
    """Displays field-by-field django-simple-history change log for a TestReport."""

    permission_required = ("reports.view_testreport",)
    template_name = "reports/report_history.html"

    def get(self, request, pk: int):
        report = get_object_or_404(TestReport, pk=pk)
        records = list(report.history.select_related("history_user").order_by("-history_date", "-history_id"))
        entries = []
        for idx, rec in enumerate(records):
            changes = []
            if idx + 1 < len(records):
                diff = rec.diff_against(records[idx + 1])
                changes = diff.changes
            entries.append({"record": rec, "changes": changes})
        return render(request, self.template_name, {"report": report, "entries": entries})
