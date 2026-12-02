"""Tests for base layout elements, flash feedback messages, badges, and UI polish."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.urls import reverse

from apps.accounts.models import Organization, UserProfile
from apps.accounts.roles import assign_user_role, sync_role_groups
from apps.core.models import AccuracyClass, EvaluationMode, MassUnit, VerdictStatus
from apps.instruments.models import Applicant, Instrument
from apps.reports import models as report_models
from apps.tests.services import update_overall_report_verdict

User = get_user_model()


@pytest.fixture
def ui_env(db):
    sync_role_groups()
    org = Organization.objects.create(name="UI Metrology Lab", code="UILAB", address="1 Lab St", country="India")
    applicant = Applicant.objects.create(name="Apex Scales", address="Plot 5")
    inst = Instrument.objects.create(
        make="Mettler",
        model_name="ICS689",
        serial_no="UI-001",
        accuracy_class=AccuracyClass.CLASS_III,
        unit=MassUnit.KG,
        max_capacity=Decimal("150"),
        min_capacity=Decimal("1"),
        d=Decimal("0.05"),
        e=Decimal("0.05"),
        n=3000,
    )
    tester = User.objects.create_user(username="ui_tester", first_name="Usha", last_name="T", password="pw")
    reviewer = User.objects.create_user(username="ui_reviewer", password="pw")
    admin = User.objects.create_user(username="ui_admin", password="pw")
    assign_user_role(tester, UserProfile.Role.TESTER, organization=org)
    assign_user_role(reviewer, UserProfile.Role.REVIEWER, organization=org)
    assign_user_role(admin, UserProfile.Role.ADMIN, organization=org)
    return {"org": org, "applicant": applicant, "inst": inst, "tester": tester, "reviewer": reviewer, "admin": admin}


@pytest.mark.django_db
class TestBaseLayoutAndFeedbackMessages:
    def test_base_layout_renders_self_hosted_bootstrap_toggler_dropdown_and_footer(self, client, ui_env):
        client.force_login(ui_env["tester"])
        resp = client.get(reverse("reports:list"))
        assert resp.status_code == 200
        html = resp.content.decode()
        assert "/static/vendor/bootstrap/bootstrap.min.css" in html
        assert "/static/vendor/bootstrap/bootstrap.bundle.min.js" in html
        assert "/static/css/theme.css" in html
        assert "/static/css/app.css" in html
        assert "cdn.jsdelivr.net" not in html
        assert 'data-bs-target="#appSidebar"' in html
        assert 'id="sidebarCollapseBtn"' in html
        assert 'id="globalSearchInput"' in html
        assert 'id="themeToggleBtn"' in html
        assert 'id="shortcutsHelpBtn"' in html
        assert "nawi-breadcrumbs" in html
        assert "Master data" in html
        assert "Skip to main content" in html
        assert "OIML R 76-1" in html
        assert "Usha T" in html

    def test_feedback_messages_on_create_invalid_submit_reject_and_approve(self, client, ui_env):
        client.force_login(ui_env["tester"])

        # Validation error message
        bad_inst_resp = client.post(reverse("instruments:create"), {"make": ""})
        assert bad_inst_resp.status_code == 200
        assert any("Please fix the highlighted fields." in m.message for m in get_messages(bad_inst_resp.wsgi_request))

        # Report create message
        create_resp = client.post(
            reverse("reports:create"),
            {
                "organization": ui_env["org"].pk,
                "applicant": ui_env["applicant"].pk,
                "instrument": ui_env["inst"].pk,
                "evaluation_mode": EvaluationMode.INITIAL,
                "test_start_date": "2026-12-01",
                "test_location": "Lab 1",
            },
            follow=True,
        )
        assert any("Report created." in m.message for m in get_messages(create_resp.wsgi_request))
        report = report_models.TestReport.objects.order_by("-id").first()

        # Report update message
        edit_resp = client.post(
            reverse("reports:edit", args=[report.pk]),
            {
                "organization": ui_env["org"].pk,
                "applicant": ui_env["applicant"].pk,
                "instrument": ui_env["inst"].pk,
                "evaluation_mode": EvaluationMode.INITIAL,
                "test_start_date": "2026-12-01",
                "test_location": "Lab 2",
            },
            follow=True,
        )
        assert any("Report updated." in m.message for m in get_messages(edit_resp.wsgi_request))

        # Mark verdicts complete, then submit -> feedback message
        report.verdicts.filter(is_applicable=True).update(status=VerdictStatus.PASS)
        update_overall_report_verdict(report)
        sub_resp = client.post(reverse("reports:submit", args=[report.pk]), follow=True)
        assert any("submitted" in m.message.lower() for m in get_messages(sub_resp.wsgi_request))

        # Reviewer rejects -> feedback message
        client.force_login(ui_env["reviewer"])
        rej_resp = client.post(
            reverse("reports:reject", args=[report.pk]),
            {"review_comments": "Check corner load"},
            follow=True,
        )
        assert any("returned for revision" in m.message.lower() for m in get_messages(rej_resp.wsgi_request))

    def test_status_and_verdict_badges_render_text_and_classes(self, client, ui_env):
        from apps.core.templatetags.nawi_badges import status_badge, verdict_badge

        assert 'nawi-badge-muted">Draft<' in status_badge("DRAFT")
        assert 'nawi-badge-warn">Changes requested<' in status_badge("CHANGES_REQUESTED")
        assert 'nawi-badge-info">Submitted<' in status_badge("SUBMITTED")
        assert 'nawi-badge-pass">Approved<' in status_badge("APPROVED")
        assert 'nawi-badge-fail">Rejected<' in status_badge("REJECTED")

        assert 'nawi-badge-pass">Pass<' in verdict_badge("PASS")
        assert 'nawi-badge-fail">Fail<' in verdict_badge("FAIL")
        assert 'nawi-badge-warn">Incomplete<' in verdict_badge("INCOMPLETE")
        assert 'nawi-badge-muted">N/A<' in verdict_badge("NA")

        report = report_models.TestReport.objects.create(
            organization=ui_env["org"],
            applicant=ui_env["applicant"],
            instrument=ui_env["inst"],
            tester=ui_env["tester"],
            evaluation_mode=EvaluationMode.INITIAL,
            report_no="NAWI/2026/BADGE-1",
            test_start_date="2026-12-01",
            status=report_models.TestReport.WorkflowStatus.CHANGES_REQUESTED,
        )
        client.force_login(ui_env["tester"])
        for url in [
            reverse("reports:list"),
            reverse("reports:detail", args=[report.pk]),
            reverse("tests:wizard_step7", args=[report.pk]),
        ]:
            resp = client.get(url)
            assert resp.status_code == 200
            html = resp.content.decode()
            assert "nawi-badge-" in html
            assert "Incomplete" in html

    def test_report_list_search_filter_sort_pagination_summary_and_empty_state(self, client, ui_env):
        client.force_login(ui_env["tester"])

        # Empty state when zero reports exist
        empty_resp = client.get(reverse("reports:list"))
        assert empty_resp.status_code == 200
        empty_html = empty_resp.content.decode()
        assert "Create your first report" in empty_html
        assert "Header only (advanced)" in empty_html

        # Create 22 reports across statuses, verdicts, and evaluation modes
        r_fail = report_models.TestReport.objects.create(
            organization=ui_env["org"],
            applicant=ui_env["applicant"],
            instrument=ui_env["inst"],
            tester=ui_env["tester"],
            evaluation_mode=EvaluationMode.IN_SERVICE,
            report_no="NAWI/2026/FIND-ME",
            test_start_date="2026-11-15",
            status=report_models.TestReport.WorkflowStatus.SUBMITTED,
            overall_verdict=VerdictStatus.FAIL,
        )
        r_app = report_models.TestReport.objects.create(
            organization=ui_env["org"],
            applicant=ui_env["applicant"],
            instrument=ui_env["inst"],
            tester=ui_env["tester"],
            evaluation_mode=EvaluationMode.INITIAL,
            report_no="NAWI/2026/APP-01",
            test_start_date="2026-11-16",
            status=report_models.TestReport.WorkflowStatus.SUBMITTED,
        )
        r_app.verdicts.filter(is_applicable=True).update(status=VerdictStatus.PASS)
        r_app.overall_verdict = VerdictStatus.PASS
        r_app.status = report_models.TestReport.WorkflowStatus.APPROVED
        r_app.save()
        for idx in range(20):
            report_models.TestReport.objects.create(
                organization=ui_env["org"],
                applicant=ui_env["applicant"],
                instrument=ui_env["inst"],
                tester=ui_env["tester"],
                evaluation_mode=EvaluationMode.INITIAL,
                report_no=f"NAWI/2026/BULK-{idx:02d}",
                test_start_date="2026-11-10",
                status=report_models.TestReport.WorkflowStatus.DRAFT,
            )

        # Page 1 has 20 rows, summary counts reflect all 22
        page1 = client.get(reverse("reports:list"))
        assert page1.status_code == 200
        assert len(page1.context["reports"]) == 20
        assert page1.context["summary_counts"]["draft"] == 20
        assert page1.context["summary_counts"]["submitted"] == 1
        assert page1.context["summary_counts"]["approved"] == 1
        assert page1.context["summary_counts"]["failed"] == 1

        page2 = client.get(reverse("reports:list"), {"page": 2})
        assert len(page2.context["reports"]) == 2

        # Search + filters + sort
        search_resp = client.get(
            reverse("reports:list"),
            {"q": "FIND-ME", "status": "SUBMITTED", "verdict": "FAIL", "evaluation_mode": "IN_SERVICE", "sort": "report_no"},
        )
        assert list(search_resp.context["reports"]) == [r_fail]

        # Serial no search also matches
        serial_resp = client.get(reverse("reports:list"), {"q": ui_env["inst"].serial_no})
        assert serial_resp.context["paginator"].count == 22

    def test_report_detail_cards_expired_standard_flag_and_sticky_actions(self, client, ui_env):
        from datetime import date
        from apps.standards.models import ReferenceStandard
        from apps.tests.models import ZeroSettingRow, ZeroSettingTest

        expired_std = ReferenceStandard.objects.create(
            organization=ui_env["org"],
            identifier="STD-EXP-01",
            description="Old Weight Set",
            weight_class=ReferenceStandard.WeightClass.M1,
            nominal_range_desc="10 kg",
            certificate_no="CERT-EXP-2024",
            calibration_date=date(2024, 1, 1),
            expiry_date=date(2025, 1, 1),
        )
        report = report_models.TestReport.objects.create(
            organization=ui_env["org"],
            applicant=ui_env["applicant"],
            instrument=ui_env["inst"],
            tester=ui_env["tester"],
            evaluation_mode=EvaluationMode.INITIAL,
            report_no="NAWI/2026/DET-1",
            test_start_date=date(2026, 12, 1),
            status=report_models.TestReport.WorkflowStatus.SUBMITTED,
        )
        report_models.ReportReferenceStandard.objects.create(
            report=report,
            reference_standard=expired_std,
            certificate_no_snapshot=expired_std.certificate_no,
            expiry_date_snapshot=expired_std.expiry_date,
        )
        z_test = ZeroSettingTest.objects.create(report=report, verdict=VerdictStatus.PASS)
        ZeroSettingRow.objects.create(
            test=z_test,
            check_type=ZeroSettingRow.CheckType.ACCURACY,
            preload_L="0",
            indication_I="0.00",
            delta_L="0.00",
            zero_error_E0="0.000",
            max_allowed_error="0.25",
            is_pass=True,
        )

        # Reviewer sees Reject & Approve, expired standard flag, collapsible test cards, sticky action bar
        client.force_login(ui_env["reviewer"])
        rev_resp = client.get(reverse("reports:detail", args=[report.pk]))
        assert rev_resp.status_code == 200
        rev_html = rev_resp.content.decode()
        assert "Overall Conformity Assessment" in rev_html
        assert "Expired at test" in rev_html
        assert "sticky-action-bar" in rev_html
        assert 'data-bs-toggle="collapse"' in rev_html
        assert "row-pass" in rev_html
        assert "Approve &amp; Generate PDF" in rev_html
        assert "Confirm Return for Revision" in rev_html

        # Tester cannot see Approve/Reject or Open Test Wizard on SUBMITTED report
        client.force_login(ui_env["tester"])
        tester_html = client.get(reverse("reports:detail", args=[report.pk])).content.decode()
        assert "Approve &amp; Generate PDF" not in tester_html
        assert "Confirm Return for Revision" not in tester_html
        assert "Open Test Wizard" not in tester_html

    def test_forms_render_fieldsets_unit_addons_help_text_and_live_preview(self, client, ui_env):
        client.force_login(ui_env["tester"])

        inst_html = client.get(reverse("instruments:create")).content.decode()
        assert 'class="nawi-fieldset"' in inst_html
        assert "input-group-text" in inst_html
        assert "n = Max / e, calculated automatically" in inst_html
        assert "Calculated Values (Read-only Preview)" in inst_html
        assert 'id="calc-n"' in inst_html
        assert "/static/js/app.js" in inst_html

        client.force_login(ui_env["admin"])
        std_html = client.get(reverse("standards:create")).content.decode()
        assert 'class="nawi-fieldset"' in std_html
        assert 'type="date"' in std_html

        client.force_login(ui_env["tester"])

        rep_html = client.get(reverse("reports:create")).content.decode()
        assert 'class="nawi-fieldset"' in rep_html
        assert 'type="date"' in rep_html

        # Inline error highlight rendered on invalid submission
        bad_rep = client.post(reverse("reports:create"), {"test_location": "Lab"})
        assert bad_rep.status_code == 200
        assert "is-invalid" in bad_rep.content.decode()

    def test_wizard_ux_stepper_units_prev_action_and_step7_submit_gate(self, client, ui_env):
        client.force_login(ui_env["tester"])

        # Step 1 includes expired standard live checker
        s1_html = client.get(reverse("tests:wizard_start")).content.decode()
        assert "std-expiry-warning" in s1_html

        report = report_models.TestReport.objects.create(
            organization=ui_env["org"],
            applicant=ui_env["applicant"],
            instrument=ui_env["inst"],
            tester=ui_env["tester"],
            evaluation_mode=EvaluationMode.INITIAL,
            report_no="NAWI/2026/WIZ-UI",
            test_start_date=date(2026, 12, 1),
        )

        # Step 3 renders stepper dots, units in column headers, sticky action bar, progress counter
        s3_html = client.get(reverse("tests:wizard_step3", args=[report.pk])).content.decode()
        assert "wizard-step-panel" in s3_html
        assert "wizard-stepper" in s3_html
        assert "step-dot-" in s3_html
        assert "Load L (kg)" in s3_html
        assert "sticky-action-bar" in s3_html
        assert 'id="weighing-progress"' in s3_html
        assert ">Back</button>" in s3_html
        assert "Save &amp; next" in s3_html

        # POST action="prev" on Step 3 saves weighing data and redirects back to Step 2
        prev_resp = client.post(
            reverse("tests:wizard_step3", args=[report.pk]),
            {
                "action": "prev",
                "hdr-ambient_temp_c": "21.0",
                "hdr-initial_zero_E0": "0.00",
                "weighing-TOTAL_FORMS": "1",
                "weighing-INITIAL_FORMS": "0",
                "weighing-MIN_NUM_FORMS": "0",
                "weighing-MAX_NUM_FORMS": "1000",
                "weighing-0-step_order": "1",
                "weighing-0-direction": "ASC",
                "weighing-0-load_L": "50.00",
                "weighing-0-indication_I": "50.00",
            },
        )
        assert prev_resp.status_code == 302
        assert reverse("tests:wizard_step2", args=[report.pk]) in prev_resp.url
        assert report.weighing_test.rows.count() == 1

        # Step 7 shows missing tests callout & disabled submit when incomplete
        s7_incomplete = client.get(reverse("tests:wizard_step7", args=[report.pk])).content.decode()
        assert "Incomplete Required Tests" in s7_incomplete
        assert 'type="submit" class="btn btn-success" disabled' in s7_incomplete

        # Once all applicable verdicts are complete, Submit is enabled
        report.verdicts.filter(is_applicable=True).update(status=VerdictStatus.PASS)
        update_overall_report_verdict(report)
        s7_complete = client.get(reverse("tests:wizard_step7", args=[report.pk])).content.decode()
        assert "Incomplete Required Tests" not in s7_complete
        assert 'type="submit" class="btn btn-success">Submit Session for Review</button>' in s7_complete

    def test_other_pages_login_list_filters_expiring_badge_and_error_templates(self, client, ui_env):
        from datetime import timedelta
        from django.template.loader import render_to_string
        from django.utils import timezone
        from apps.standards.models import ReferenceStandard

        # Login page branding & standalone split layout (no top navbar)
        login_resp = client.get(reverse("accounts:login"))
        assert login_resp.status_code == 200
        login_html = login_resp.content.decode()
        assert "<title>Sign in | NAWI R 76</title>" in login_html
        assert "NAWI Test Reports" in login_html
        assert "OIML R 76 test reports, calculated and checked." in login_html
        assert "Welcome back" in login_html
        assert "auth.css" in login_html
        assert "navbar-toggler" not in login_html
        assert 'autocomplete="username"' in login_html
        assert 'autocomplete="current-password"' in login_html
        assert "autofocus" in login_html

        # Wrong password renders 200 with generic error (never reveals which field was wrong)
        bad_login = client.post(
            reverse("accounts:login"),
            {"username": "ui_tester", "password": "wrong-password"},
        )
        assert bad_login.status_code == 200
        bad_html = bad_login.content.decode()
        assert "Incorrect username or password" in bad_html
        assert 'role="alert"' in bad_html

        # Correct login redirects to reports list; authenticated GET redirects cleanly
        good_login = client.post(
            reverse("accounts:login"),
            {"username": "ui_tester", "password": "pw"},
        )
        assert good_login.status_code == 302
        assert good_login["Location"] == reverse("reports:list")
        assert client.get(reverse("accounts:login")).status_code == 302

        # Logout redirects to login with signed-out message
        logout_resp = client.post(reverse("accounts:logout"), follow=True)
        assert logout_resp.status_code == 200
        assert "You have been signed out." in logout_resp.content.decode()

        # Reference weights: Valid, Expiring in 30 days, Expired
        today = timezone.localdate()
        ReferenceStandard.objects.create(
            organization=ui_env["org"],
            identifier="STD-SOON",
            description="Expiring Weight",
            weight_class=ReferenceStandard.WeightClass.F1,
            nominal_range_desc="1 kg",
            certificate_no="CERT-SOON",
            calibration_date=today - timedelta(days=350),
            expiry_date=today + timedelta(days=15),
        )
        ReferenceStandard.objects.create(
            organization=ui_env["org"],
            identifier="STD-VALID",
            description="Valid Weight",
            weight_class=ReferenceStandard.WeightClass.E2,
            nominal_range_desc="500 g",
            certificate_no="CERT-VALID",
            calibration_date=today - timedelta(days=30),
            expiry_date=today + timedelta(days=330),
        )

        client.force_login(ui_env["admin"])
        std_html = client.get(reverse("standards:list")).content.decode()
        assert "Expiring in 30 days" in std_html
        assert "Valid" in std_html

        expiring_resp = client.get(reverse("standards:list"), {"status": "expiring"})
        assert [s.identifier for s in expiring_resp.context["standards"]] == ["STD-SOON"]

        # Applicants search + Users search/status filter + Organizations search
        app_resp = client.get(reverse("instruments:applicant_list"), {"q": "Apex"})
        assert app_resp.status_code == 200
        assert len(app_resp.context["applicants"]) == 1

        usr_resp = client.get(reverse("accounts:user_list"), {"q": "ui_tester", "status": "active"})
        assert usr_resp.status_code == 200
        assert [u.username for u in usr_resp.context["users"]] == ["ui_tester"]

        org_resp = client.get(reverse("accounts:organization_list"), {"q": "UILAB"})
        assert org_resp.status_code == 200
        assert len(org_resp.context["organizations"]) == 1

        # Styled error templates extend base.html cleanly even with empty context (500)
        assert "Back to Reports" in render_to_string("403.html", {})
        assert "Back to Reports" in render_to_string("404.html", {})
        rendered_500 = render_to_string("500.html", {})
        assert "Unexpected Server Error" in rendered_500
        assert "Back to Reports" in rendered_500
        assert "NAWI R 76-2" in rendered_500

    def test_role_sidebar_navigation_and_all_pages_render_for_admin_tester_reviewer(self, client, ui_env):
        report = report_models.TestReport.objects.create(
            organization=ui_env["org"],
            applicant=ui_env["applicant"],
            instrument=ui_env["inst"],
            tester=ui_env["tester"],
            evaluation_mode=EvaluationMode.INITIAL,
            report_no="NAWI/2026/SHELL-1",
            test_start_date="2026-12-01",
            status=report_models.TestReport.WorkflowStatus.SUBMITTED,
        )

        # Admin sees Administration (Users & Roles, Organizations) + Work + Master data
        client.force_login(ui_env["admin"])
        for url in [
            reverse("reports:list"),
            reverse("reports:detail", args=[report.pk]),
            reverse("reports:history", args=[report.pk]),
            reverse("instruments:list"),
            reverse("instruments:detail", args=[ui_env["inst"].pk]),
            reverse("instruments:applicant_list"),
            reverse("standards:list"),
            reverse("accounts:user_list"),
            reverse("accounts:organization_list"),
        ]:
            resp = client.get(url)
            assert resp.status_code == 200
            html = resp.content.decode()
            assert "Users &amp; Roles" in html
            assert "Organizations" in html

        # Tester sees Work + Master data, NOT Administration
        client.force_login(ui_env["tester"])
        t_html = client.get(reverse("reports:list")).content.decode()
        assert "New Report" in t_html
        assert "Administration" not in t_html

        # Reviewer sees Reports + Master data, NOT New Report / Administration
        client.force_login(ui_env["reviewer"])
        r_html = client.get(reverse("reports:list")).content.decode()
        assert "Reports" in r_html
        assert "Needs your review" in r_html
        assert "Administration" not in r_html


    def test_flash_messages_render_as_dismissible_toasts(self, client, ui_env):
        client.force_login(ui_env["tester"])

        # Validation error renders sticky error toast (auto-dismiss disabled)
        bad_resp = client.post(reverse("instruments:create"), {"make": ""})
        assert bad_resp.status_code == 200
        bad_html = bad_resp.content.decode()
        assert 'data-nawi-toast="true"' in bad_html
        assert 'data-nawi-toast-auto="false"' in bad_html
        assert "Please fix the highlighted fields." in bad_html

        # Success message renders auto-dismissing toast (~5s)
        ok_resp = client.post(
            reverse("reports:create"),
            {
                "organization": ui_env["org"].pk,
                "applicant": ui_env["applicant"].pk,
                "instrument": ui_env["inst"].pk,
                "evaluation_mode": EvaluationMode.INITIAL,
                "test_start_date": "2026-12-01",
                "test_location": "Lab 1",
            },
            follow=True,
        )
        ok_html = ok_resp.content.decode()
        assert 'data-nawi-toast="true"' in ok_html
        assert 'data-nawi-toast-auto="true"' in ok_html
        assert "Report created." in ok_html

    def test_report_list_role_shortcuts_and_floating_label_forms(self, client, ui_env):
        draft_rep = report_models.TestReport.objects.create(
            organization=ui_env["org"],
            applicant=ui_env["applicant"],
            instrument=ui_env["inst"],
            tester=ui_env["tester"],
            evaluation_mode=EvaluationMode.INITIAL,
            report_no="NAWI/2026/MY-DRAFT",
            test_start_date="2026-12-01",
            status=report_models.TestReport.WorkflowStatus.DRAFT,
        )
        sub_rep = report_models.TestReport.objects.create(
            organization=ui_env["org"],
            applicant=ui_env["applicant"],
            instrument=ui_env["inst"],
            tester=ui_env["tester"],
            evaluation_mode=EvaluationMode.INITIAL,
            report_no="NAWI/2026/FOR-REVIEW",
            test_start_date="2026-12-01",
            status=report_models.TestReport.WorkflowStatus.SUBMITTED,
        )

        # Tester sees "My drafts" shortcut and gets own draft
        client.force_login(ui_env["tester"])
        t_resp = client.get(reverse("reports:list"), {"shortcut": "my_drafts"})
        assert t_resp.status_code == 200
        assert "My drafts" in t_resp.content.decode()
        assert list(t_resp.context["reports"]) == [draft_rep]

        # Reviewer sees "Needs your review" shortcut and gets submitted report by others
        client.force_login(ui_env["reviewer"])
        r_resp = client.get(reverse("reports:list"), {"shortcut": "needs_review"})
        assert r_resp.status_code == 200
        assert "Needs your review" in r_resp.content.decode()
        assert list(r_resp.context["reports"]) == [sub_rep]

        # Forms render FloatingField inputs and sticky save bar
        client.force_login(ui_env["admin"])
        inst_html = client.get(reverse("instruments:create")).content.decode()
        assert "form-floating" in inst_html
        assert "sticky-action-bar" in inst_html








