"""Role-based access control (RBAC) mixins backed by Django Groups & Permissions."""

from __future__ import annotations

from django.contrib.auth.mixins import AccessMixin, LoginRequiredMixin, PermissionRequiredMixin
from django.core.exceptions import PermissionDenied

from apps.accounts.models import UserProfile
from apps.accounts.roles import user_has_role


class RolePermissionMixin(LoginRequiredMixin, PermissionRequiredMixin):
    """Enforce login, optional role group membership, and Django model permissions.

    - Unauthenticated requests redirect to ``LOGIN_URL`` (HTTP 302).
    - Authenticated requests lacking the required role or permission raise
      ``PermissionDenied`` (HTTP 403).
    """

    required_roles: tuple[str, ...] = ()
    permission_required: str | tuple[str, ...] = ()

    def has_permission(self) -> bool:
        if self.required_roles and not user_has_role(self.request.user, *self.required_roles):
            return False
        if self.permission_required:
            return super().has_permission()
        return True

    def handle_no_permission(self):
        if self.request.user.is_authenticated:
            raise PermissionDenied(self.get_permission_denied_message())
        return super().handle_no_permission()


class AdminRequiredMixin(RolePermissionMixin):
    """Restrict access to users in the Admin group (or superusers)."""

    required_roles = (UserProfile.Role.ADMIN,)


class TesterRequiredMixin(RolePermissionMixin):
    """Restrict access to Testers and Admins."""

    required_roles = (UserProfile.Role.TESTER, UserProfile.Role.ADMIN)


class ReviewerRequiredMixin(RolePermissionMixin):
    """Restrict access to Reviewers and Admins."""

    required_roles = (UserProfile.Role.REVIEWER, UserProfile.Role.ADMIN)


class ReportCreateMixin(TesterRequiredMixin):
    """Allow Testers and Admins to create TestReports."""

    permission_required = ("reports.add_testreport",)


def ensure_report_owner_or_admin(user, report) -> None:
    """Allow only the report's assigned tester or an Admin/superuser to modify or submit it."""
    if user_has_role(user, UserProfile.Role.ADMIN):
        return
    if report.tester_id != getattr(user, "pk", None):
        raise PermissionDenied("Only the report's tester or an Admin can modify or submit this report.")


class ReportEditMixin(TesterRequiredMixin):
    """Allow the owning Tester or an Admin to edit Draft or Changes-Requested TestReports."""

    permission_required = ("reports.change_testreport",)

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not self.has_permission():
            return self.handle_no_permission()
        report = self.get_object()
        ensure_report_owner_or_admin(request.user, report)
        if report.status not in (report.WorkflowStatus.DRAFT, report.WorkflowStatus.CHANGES_REQUESTED):
            raise PermissionDenied(f"Report in status '{report.status}' cannot be edited.")
        return super(AccessMixin, self).dispatch(request, *args, **kwargs)


class ReportSubmitMixin(TesterRequiredMixin):
    """Allow the owning Tester or an Admin to submit Draft reports for review."""

    permission_required = ("reports.submit_testreport",)

    def ensure_owner_or_admin(self, report) -> None:
        ensure_report_owner_or_admin(self.request.user, report)


class ReportApproveMixin(ReviewerRequiredMixin):
    """Allow Reviewers and Admins to approve reports, enforcing separation of duties."""

    permission_required = ("reports.approve_testreport",)

    def ensure_not_report_tester(self, report) -> None:
        if report.tester_id == self.request.user.pk:
            raise PermissionDenied("Testers cannot approve their own test reports (separation of duties).")


class ReportRejectMixin(ReviewerRequiredMixin):
    """Allow Reviewers and Admins to return submitted reports for revision."""

    permission_required = ("reports.reject_testreport",)

    def ensure_not_report_tester(self, report) -> None:
        if report.tester_id == self.request.user.pk:
            raise PermissionDenied("Testers cannot review their own test reports (separation of duties).")
