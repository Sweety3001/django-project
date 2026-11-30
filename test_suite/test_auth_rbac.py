"""Tests for login/logout, Django Group role setup, and RBAC permission mixins."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.urls import reverse

from apps.accounts.models import Organization, UserProfile
from apps.accounts.roles import assign_user_role, sync_role_groups
from apps.core.models import AccuracyClass, EvaluationMode, MassUnit, VerdictStatus
from apps.instruments.models import Applicant, Instrument
from apps.reports import models as report_models


def _mark_all_applicable_pass(report: report_models.TestReport) -> None:
    report.verdicts.filter(is_applicable=True).update(status=VerdictStatus.PASS)
    report.overall_verdict = VerdictStatus.PASS
    report.save(update_fields=["overall_verdict", "updated_at"])

User = get_user_model()


@pytest.fixture
def rbac_env(db):
    sync_role_groups()
    org = Organization.objects.create(
        name="Metrology Lab",
        code="MLAB-1",
        address="100 Standard Rd",
        country="India",
    )
    applicant = Applicant.objects.create(name="ScaleCorp", address="Tech Park")
    instrument = Instrument.objects.create(
        make="Mettler",
        model_name="IND236",
        serial_no="RBAC-01",
        accuracy_class=AccuracyClass.CLASS_III,
        unit=MassUnit.KG,
        max_capacity=Decimal("150"),
        min_capacity=Decimal("1"),
        d=Decimal("0.05"),
        e=Decimal("0.05"),
        n=3000,
    )

    tester = User.objects.create_user(username="tester_u", password="pw123")
    reviewer = User.objects.create_user(username="reviewer_u", password="pw123")
    admin_user = User.objects.create_user(username="admin_u", password="pw123")

    assign_user_role(tester, UserProfile.Role.TESTER, organization=org)
    assign_user_role(reviewer, UserProfile.Role.REVIEWER, organization=org)
    assign_user_role(admin_user, UserProfile.Role.ADMIN, organization=org)

    return {
        "org": org,
        "applicant": applicant,
        "instrument": instrument,
        "tester": tester,
        "reviewer": reviewer,
        "admin_user": admin_user,
    }


@pytest.mark.django_db
class TestGroupsAndPermissionsSetup:
    def test_sync_role_groups_and_setup_roles_command(self):
        call_command("setup_roles")
        admin_g = Group.objects.get(name="Admin")
        tester_g = Group.objects.get(name="Tester")
        reviewer_g = Group.objects.get(name="Reviewer")

        assert tester_g.permissions.filter(codename="add_testreport").exists()
        assert tester_g.permissions.filter(codename="change_testreport").exists()
        assert tester_g.permissions.filter(codename="submit_testreport").exists()
        assert not tester_g.permissions.filter(codename="approve_testreport").exists()

        assert reviewer_g.permissions.filter(codename="view_testreport").exists()
        assert reviewer_g.permissions.filter(codename="approve_testreport").exists()
        assert reviewer_g.permissions.filter(codename="reject_testreport").exists()
        assert not reviewer_g.permissions.filter(codename="add_testreport").exists()
        assert not reviewer_g.permissions.filter(codename="change_testreport").exists()

        assert admin_g.permissions.filter(codename="approve_testreport").exists()
        assert admin_g.permissions.filter(codename="add_testreport").exists()
        assert admin_g.permissions.filter(codename="view_user").exists()

    def test_assign_user_role_switches_group_and_profile(self, rbac_env):
        tester = rbac_env["tester"]
        assert tester.has_perm("reports.add_testreport")
        assert not tester.has_perm("reports.approve_testreport")

        assign_user_role(tester, UserProfile.Role.REVIEWER)
        tester.refresh_from_db()
        # Clear cached permissions on User instance before checking has_perm
        tester = User.objects.get(pk=tester.pk)
        assert tester.profile.role == UserProfile.Role.REVIEWER
        assert tester.groups.filter(name="Reviewer").exists()
        assert not tester.groups.filter(name="Tester").exists()
        assert tester.has_perm("reports.approve_testreport")
        assert not tester.has_perm("reports.add_testreport")


@pytest.mark.django_db
class TestLoginLogoutAndRBACViews:
    def test_anonymous_users_redirect_to_login(self, client):
        for url_name in ("reports:list", "reports:create", "accounts:user_list"):
            resp = client.get(reverse(url_name))
            assert resp.status_code == 302
            assert reverse("accounts:login") in resp["Location"]

    def test_login_and_post_logout_flow(self, client, rbac_env):
        login_url = reverse("accounts:login")
        assert client.get(login_url).status_code == 200

        resp = client.post(login_url, {"username": "tester_u", "password": "pw123"})
        assert resp.status_code == 302
        assert resp["Location"] == reverse("reports:list")

        logout_resp = client.post(reverse("accounts:logout"))
        assert logout_resp.status_code == 302
        assert logout_resp["Location"] == login_url

        # Verify session is cleared
        assert client.get(reverse("reports:list")).status_code == 302

    def test_tester_can_create_edit_submit_but_cannot_approve_or_manage_users(self, client, rbac_env):
        client.force_login(rbac_env["tester"])

        # Can create report (report_no is auto-generated because tester is not Admin)
        create_resp = client.post(
            reverse("reports:create"),
            {
                "organization": rbac_env["org"].pk,
                "applicant": rbac_env["applicant"].pk,
                "instrument": rbac_env["instrument"].pk,
                "evaluation_mode": EvaluationMode.TYPE_EVAL,
                "test_start_date": "2026-11-10",
                "test_location": "Lab 1",
            },
        )
        assert create_resp.status_code == 302
        report = report_models.TestReport.objects.order_by("-id").first()
        assert report.report_no == "NAWI/2026/0001"
        assert report.tester == rbac_env["tester"]
        assert report.status == report_models.TestReport.WorkflowStatus.DRAFT

        # Can edit while Draft
        edit_resp = client.post(
            reverse("reports:edit", args=[report.pk]),
            {
                "organization": rbac_env["org"].pk,
                "applicant": rbac_env["applicant"].pk,
                "instrument": rbac_env["instrument"].pk,
                "evaluation_mode": EvaluationMode.TYPE_EVAL,
                "test_start_date": "2026-11-10",
                "test_location": "Lab 2",
            },
        )
        assert edit_resp.status_code == 302
        report.refresh_from_db()
        assert report.test_location == "Lab 2"
        assert report.report_no == "NAWI/2026/0001"

        # Complete mandatory verdicts, then submit
        _mark_all_applicable_pass(report)
        submit_resp = client.post(reverse("reports:submit", args=[report.pk]))
        assert submit_resp.status_code == 302
        report.refresh_from_db()
        assert report.status == report_models.TestReport.WorkflowStatus.SUBMITTED

        # Cannot edit once Submitted
        assert client.get(reverse("reports:edit", args=[report.pk])).status_code == 403
        # Cannot approve or reject
        assert client.post(reverse("reports:approve", args=[report.pk])).status_code == 403
        assert client.post(reverse("reports:reject", args=[report.pk])).status_code == 403
        # Cannot access Admin user management
        assert client.get(reverse("accounts:user_list")).status_code == 403

    def test_reviewer_can_approve_and_reject_others_but_cannot_create_edit_or_self_approve(self, client, rbac_env):
        report = report_models.TestReport.objects.create(
            report_no="R76-2026-REV-1",
            organization=rbac_env["org"],
            applicant=rbac_env["applicant"],
            instrument=rbac_env["instrument"],
            test_start_date=date(2026, 11, 10),
            test_location="Lab 1",
            tester=rbac_env["tester"],
            status=report_models.TestReport.WorkflowStatus.SUBMITTED,
        )
        _mark_all_applicable_pass(report)

        client.force_login(rbac_env["reviewer"])
        assert client.get(reverse("reports:list")).status_code == 200
        assert client.get(reverse("reports:detail", args=[report.pk])).status_code == 200

        # Cannot create, edit, or manage users
        assert client.get(reverse("reports:create")).status_code == 403
        assert client.get(reverse("reports:edit", args=[report.pk])).status_code == 403
        assert client.get(reverse("accounts:user_list")).status_code == 403

        # Reject returns report to CHANGES_REQUESTED
        reject_resp = client.post(
            reverse("reports:reject", args=[report.pk]),
            {"review_comments": "Missing eccentricity center check"},
        )
        assert reject_resp.status_code == 302
        report.refresh_from_db()
        assert report.status == report_models.TestReport.WorkflowStatus.CHANGES_REQUESTED

        # Tester resubmits, Reviewer approves
        client.force_login(rbac_env["tester"])
        assert client.post(reverse("reports:submit", args=[report.pk])).status_code == 302

        client.force_login(rbac_env["reviewer"])
        approve_resp = client.post(reverse("reports:approve", args=[report.pk]))
        assert approve_resp.status_code == 302
        report.refresh_from_db()
        assert report.status == report_models.TestReport.WorkflowStatus.APPROVED
        assert report.reviewer == rbac_env["reviewer"]

        # Reviewer cannot self-approve if listed as tester
        own_report = report_models.TestReport.objects.create(
            report_no="R76-2026-SELF-1",
            organization=rbac_env["org"],
            applicant=rbac_env["applicant"],
            instrument=rbac_env["instrument"],
            test_start_date=date(2026, 11, 10),
            test_location="Lab 1",
            tester=rbac_env["reviewer"],
            status=report_models.TestReport.WorkflowStatus.SUBMITTED,
        )
        assert client.post(reverse("reports:approve", args=[own_report.pk])).status_code == 403

    def test_admin_can_manage_users_create_edit_and_approve_others_reports(self, client, rbac_env):
        client.force_login(rbac_env["admin_user"])
        assert client.get(reverse("accounts:user_list")).status_code == 200
        assert client.get(reverse("reports:create")).status_code == 200

        # Admin can approve a report tested by another user
        other_report = report_models.TestReport.objects.create(
            report_no="R76-2026-ADM-1",
            organization=rbac_env["org"],
            applicant=rbac_env["applicant"],
            instrument=rbac_env["instrument"],
            test_start_date=date(2026, 11, 10),
            test_location="Lab 1",
            tester=rbac_env["tester"],
            status=report_models.TestReport.WorkflowStatus.SUBMITTED,
        )
        _mark_all_applicable_pass(other_report)
        assert client.post(reverse("reports:approve", args=[other_report.pk])).status_code == 302
        other_report.refresh_from_db()
        assert other_report.status == report_models.TestReport.WorkflowStatus.APPROVED


@pytest.mark.django_db
class TestTesterOwnershipAndReadOnlyReviewer:
    def test_other_tester_blocked_while_owner_and_admin_can_edit_draft_and_reviewer_stays_readonly(
        self, client, rbac_env
    ):
        other_tester = User.objects.create_user(username="tester_other", password="pw123")
        assign_user_role(other_tester, UserProfile.Role.TESTER, organization=rbac_env["org"])

        draft = report_models.TestReport.objects.create(
            organization=rbac_env["org"],
            applicant=rbac_env["applicant"],
            instrument=rbac_env["instrument"],
            evaluation_mode=EvaluationMode.INITIAL,
            test_start_date=date(2026, 11, 28),
            test_location="Owner Lab",
            tester=rbac_env["tester"],
            status=report_models.TestReport.WorkflowStatus.DRAFT,
        )

        protected_wizard_routes = (
            "tests:wizard_step1_edit",
            "tests:wizard_step2",
            "tests:wizard_step3",
            "tests:wizard_step4",
            "tests:wizard_step5",
            "tests:wizard_step6",
            "tests:wizard_step7",
        )

        # Second tester can view detail (no edit/wizard buttons) but gets 403 on all edit/wizard/submit views
        client.force_login(other_tester)
        detail_resp = client.get(reverse("reports:detail", args=[draft.pk]))
        assert detail_resp.status_code == 200
        assert "Open Test Wizard" not in detail_resp.content.decode()

        assert client.get(reverse("reports:edit", args=[draft.pk])).status_code == 403
        assert client.post(reverse("reports:edit", args=[draft.pk]), {"test_location": "Hijack"}).status_code == 403
        assert client.post(reverse("reports:submit", args=[draft.pk])).status_code == 403
        assert client.get(reverse("tests:wizard_propose_loads", args=[draft.pk])).status_code == 403
        assert (
            client.post(
                reverse("tests:wizard_preview", args=[draft.pk, "weighing"]),
                data='{"rows": []}',
                content_type="application/json",
            ).status_code
            == 403
        )
        for route_name in protected_wizard_routes:
            assert client.get(reverse(route_name, args=[draft.pk])).status_code == 403
            assert client.post(reverse(route_name, args=[draft.pk]), {}).status_code == 403

        # Reviewer stays strictly read-only across detail, report edit, and wizard
        client.force_login(rbac_env["reviewer"])
        rev_detail = client.get(reverse("reports:detail", args=[draft.pk]))
        assert rev_detail.status_code == 200
        assert "Open Test Wizard" not in rev_detail.content.decode()
        assert client.get(reverse("reports:edit", args=[draft.pk])).status_code == 403
        for route_name in protected_wizard_routes:
            assert client.get(reverse(route_name, args=[draft.pk])).status_code == 403

        # Owning tester CAN open and edit their own draft in report edit and wizard
        client.force_login(rbac_env["tester"])
        assert client.get(reverse("reports:edit", args=[draft.pk])).status_code == 200
        assert client.get(reverse("tests:wizard_propose_loads", args=[draft.pk])).status_code == 200
        for route_name in protected_wizard_routes:
            assert client.get(reverse(route_name, args=[draft.pk])).status_code == 200

        # Admin CAN also open and edit any tester's draft
        client.force_login(rbac_env["admin_user"])
        assert client.get(reverse("reports:edit", args=[draft.pk])).status_code == 200
        assert client.get(reverse("tests:wizard_propose_loads", args=[draft.pk])).status_code == 200
        for route_name in protected_wizard_routes:
            assert client.get(reverse(route_name, args=[draft.pk])).status_code == 200
