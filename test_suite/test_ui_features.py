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
    assign_user_role(tester, UserProfile.Role.TESTER, organization=org)
    assign_user_role(reviewer, UserProfile.Role.REVIEWER, organization=org)
    return {"org": org, "applicant": applicant, "inst": inst, "tester": tester, "reviewer": reviewer}


@pytest.mark.django_db
class TestBaseLayoutAndFeedbackMessages:
    def test_base_layout_renders_self_hosted_bootstrap_toggler_dropdown_and_footer(self, client, ui_env):
        client.force_login(ui_env["tester"])
        resp = client.get(reverse("reports:list"))
        assert resp.status_code == 200
        html = resp.content.decode()
        assert "/static/vendor/bootstrap/bootstrap.min.css" in html
        assert "/static/vendor/bootstrap/bootstrap.bundle.min.js" in html
        assert "/static/css/app.css" in html
        assert "cdn.jsdelivr.net" not in html
        assert 'class="navbar-toggler"' in html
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
