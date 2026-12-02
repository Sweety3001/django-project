"""Tests for Admin-only in-app user management (create, edit, password reset, AuditLog)."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.urls import reverse

from apps.accounts.models import Organization, UserProfile
from apps.accounts.roles import assign_user_role, sync_role_groups
from apps.core.models import AuditLog

User = get_user_model()


@pytest.fixture
def user_mgmt_env(db):
    sync_role_groups()
    org1 = Organization.objects.create(
        name="Lab Alpha",
        code="LAB-A",
        address="1 Alpha Way",
        country="India",
    )
    org2 = Organization.objects.create(
        name="Lab Beta",
        code="LAB-B",
        address="2 Beta Way",
        country="India",
    )
    admin_user = User.objects.create_user(username="app_admin", password="AdminPass!2026")
    tester = User.objects.create_user(username="app_tester", password="TesterPass!2026")
    reviewer = User.objects.create_user(username="app_reviewer", password="ReviewerPass!2026")
    assign_user_role(admin_user, UserProfile.Role.ADMIN, organization=org1)
    assign_user_role(tester, UserProfile.Role.TESTER, organization=org1)
    assign_user_role(reviewer, UserProfile.Role.REVIEWER, organization=org1)
    return {
        "org1": org1,
        "org2": org2,
        "admin": admin_user,
        "tester": tester,
        "reviewer": reviewer,
    }


@pytest.mark.django_db
class TestAdminUserManagementViews:
    def test_only_admin_can_access_user_management_views(self, client, user_mgmt_env):
        target = user_mgmt_env["tester"]
        routes = (
            reverse("accounts:user_list"),
            reverse("accounts:user_create"),
            reverse("accounts:user_edit", args=[target.pk]),
            reverse("accounts:user_password_reset", args=[target.pk]),
        )

        for url in routes:
            anon_resp = client.get(url)
            assert anon_resp.status_code == 302
            assert reverse("accounts:login") in anon_resp["Location"]

        for non_admin in (user_mgmt_env["tester"], user_mgmt_env["reviewer"]):
            client.force_login(non_admin)
            for url in routes:
                assert client.get(url).status_code == 403
                assert client.post(url, {}).status_code == 403

        client.force_login(user_mgmt_env["admin"])
        for url in routes:
            assert client.get(url).status_code == 200

    def test_admin_creates_tester_assigns_group_without_staff_and_logs_audit(self, client, user_mgmt_env):
        client.force_login(user_mgmt_env["admin"])
        create_url = reverse("accounts:user_create")

        # Weak/common password fails validation
        bad_resp = client.post(
            create_url,
            {
                "username": "new_tester",
                "first_name": "Neha",
                "last_name": "Sharma",
                "email": "neha@example.com",
                "role": UserProfile.Role.TESTER,
                "organization": user_mgmt_env["org1"].pk,
                "designation": "Metrologist",
                "password1": "password123",
                "password2": "password123",
            },
        )
        assert bad_resp.status_code == 200
        assert not User.objects.filter(username="new_tester").exists()

        secret = "Str0ng!Nawi#2026"
        ok_resp = client.post(
            create_url,
            {
                "username": "new_tester",
                "first_name": "Neha",
                "last_name": "Sharma",
                "email": "neha@example.com",
                "role": UserProfile.Role.TESTER,
                "organization": user_mgmt_env["org1"].pk,
                "designation": "Junior Metrologist",
                "password1": secret,
                "password2": secret,
            },
            follow=True,
        )
        assert ok_resp.status_code == 200
        created = User.objects.get(username="new_tester")
        assert created.is_staff is False
        assert created.is_superuser is False
        assert created.is_active is True
        assert created.profile.role == UserProfile.Role.TESTER
        assert created.profile.organization == user_mgmt_env["org1"]
        assert created.profile.designation == "Junior Metrologist"
        assert created.groups.filter(name="Tester").exists()
        assert created.has_perm("reports.add_testreport")
        assert not created.has_perm("reports.approve_testreport")

        # UI shows Add User, Active badge, Edit/Reset links, and success message
        html = ok_resp.content.decode()
        assert "Add User" in html
        assert "Reset Password" in html
        assert "Active" in html
        assert any("created successfully" in m.message for m in get_messages(ok_resp.wsgi_request))

        # AuditLog created and password never logged
        log = AuditLog.objects.get(action="USER_CREATE", target_id=str(created.pk))
        assert log.actor == user_mgmt_env["admin"]
        assert secret not in str(log.new_values)
        assert log.new_values["role"] == UserProfile.Role.TESTER

        # Created Admin also keeps is_staff=False (Django /admin stays superuser-only)
        adm2_resp = client.post(
            create_url,
            {
                "username": "new_admin_app",
                "first_name": "Kiran",
                "last_name": "Admin",
                "email": "kiran@example.com",
                "role": UserProfile.Role.ADMIN,
                "organization": user_mgmt_env["org1"].pk,
                "designation": "Lab Lead",
                "password1": secret,
                "password2": secret,
            },
        )
        assert adm2_resp.status_code == 302
        adm2 = User.objects.get(username="new_admin_app")
        assert adm2.is_staff is False
        assert adm2.is_superuser is False
        assert adm2.groups.filter(name="Admin").exists()

    def test_update_role_deactivate_blocks_login_and_blocks_self_demotion_or_deactivation(
        self, client, user_mgmt_env
    ):
        admin_user = user_mgmt_env["admin"]
        target = user_mgmt_env["tester"]
        client.force_login(admin_user)

        # Self-demotion and self-deactivation must be blocked
        self_resp = client.post(
            reverse("accounts:user_edit", args=[admin_user.pk]),
            {
                "first_name": "Self",
                "last_name": "Admin",
                "email": "admin@example.com",
                "role": UserProfile.Role.TESTER,
                "organization": user_mgmt_env["org1"].pk,
                "designation": "Lead",
                "is_active": "",  # False
            },
        )
        assert self_resp.status_code == 200
        form_errors = self_resp.context["form"].errors
        assert "role" in form_errors
        assert "is_active" in form_errors
        admin_user.refresh_from_db()
        assert admin_user.is_active is True
        assert admin_user.profile.role == UserProfile.Role.ADMIN
        assert admin_user.groups.filter(name="Admin").exists()

        # Promote target tester -> reviewer, change org & deactivate
        edit_resp = client.post(
            reverse("accounts:user_edit", args=[target.pk]),
            {
                "first_name": "App",
                "last_name": "Reviewer",
                "email": "app_rev@example.com",
                "role": UserProfile.Role.REVIEWER,
                "organization": user_mgmt_env["org2"].pk,
                "designation": "Signatory",
                "is_active": "",  # False -> deactivated
            },
            follow=True,
        )
        assert edit_resp.status_code == 200
        target = User.objects.get(pk=target.pk)
        assert target.is_active is False
        assert target.is_staff is False
        assert target.profile.role == UserProfile.Role.REVIEWER
        assert target.profile.organization == user_mgmt_env["org2"]
        assert target.profile.designation == "Signatory"
        assert target.groups.filter(name="Reviewer").exists()
        assert not target.groups.filter(name="Tester").exists()
        assert "Inactive" in edit_resp.content.decode()

        assert AuditLog.objects.filter(
            action="USER_ROLE_CHANGE",
            target_id=str(target.pk),
            old_values={"role": UserProfile.Role.TESTER},
            new_values={"role": UserProfile.Role.REVIEWER},
        ).exists()
        assert AuditLog.objects.filter(
            action="USER_DEACTIVATE",
            target_id=str(target.pk),
            old_values={"is_active": True},
            new_values={"is_active": False},
        ).exists()

        # Deactivated user cannot log in
        client.logout()
        login_resp = client.post(
            reverse("accounts:login"),
            {"username": target.username, "password": "TesterPass!2026"},
        )
        assert login_resp.status_code == 200
        assert not login_resp.wsgi_request.user.is_authenticated

    def test_admin_password_reset_updates_password_and_logs_audit_without_password(
        self, client, user_mgmt_env
    ):
        admin_user = user_mgmt_env["admin"]
        target = user_mgmt_env["reviewer"]
        client.force_login(admin_user)

        new_pw = "R3setP@ss!2026"
        reset_resp = client.post(
            reverse("accounts:user_password_reset", args=[target.pk]),
            {"new_password1": new_pw, "new_password2": new_pw},
            follow=True,
        )
        assert reset_resp.status_code == 200
        assert any("Password reset" in m.message for m in get_messages(reset_resp.wsgi_request))

        target.refresh_from_db()
        assert target.is_staff is False
        assert target.check_password(new_pw) is True

        log = AuditLog.objects.get(action="USER_PASSWORD_RESET", target_id=str(target.pk))
        assert new_pw not in str(log.new_values)
        assert new_pw not in str(log.old_values)
        assert new_pw not in log.reason

        # User can log in with the new password
        client.logout()
        login_resp = client.post(
            reverse("accounts:login"),
            {"username": target.username, "password": new_pw},
        )
        assert login_resp.status_code == 302
        assert login_resp["Location"] == reverse("reports:list")
