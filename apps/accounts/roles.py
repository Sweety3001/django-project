"""Django Group and Permission definitions for Admin, Tester, and Reviewer roles."""

from __future__ import annotations

from django.contrib.auth.models import Group, Permission
from django.db import transaction

from apps.accounts.models import Organization, UserProfile

LOCAL_APP_LABELS = ("accounts", "core", "instruments", "standards", "reports", "r76_tests")

ROLE_TO_GROUP: dict[str, str] = {
    UserProfile.Role.ADMIN: "Admin",
    UserProfile.Role.TESTER: "Tester",
    UserProfile.Role.REVIEWER: "Reviewer",
}

# Explicit permissions granted to Tester and Reviewer; Admin receives all local app permissions.
TESTER_PERMISSIONS: tuple[tuple[str, str], ...] = (
    # Accounts & Standards (read-only)
    ("accounts", "view_organization"),
    ("standards", "view_referencestandard"),
    # Instruments (create, edit, view)
    ("instruments", "view_applicant"),
    ("instruments", "add_applicant"),
    ("instruments", "change_applicant"),
    ("instruments", "view_instrument"),
    ("instruments", "add_instrument"),
    ("instruments", "change_instrument"),
    ("instruments", "view_instrumentrange"),
    ("instruments", "add_instrumentrange"),
    ("instruments", "change_instrumentrange"),
    # Reports (create, edit, submit, view — NOT approve or reject)
    ("reports", "view_testreport"),
    ("reports", "add_testreport"),
    ("reports", "change_testreport"),
    ("reports", "submit_testreport"),
    ("reports", "view_reportreferencestandard"),
    ("reports", "add_reportreferencestandard"),
    ("reports", "change_reportreferencestandard"),
    ("reports", "delete_reportreferencestandard"),
    ("reports", "view_testverdict"),
    ("reports", "add_testverdict"),
    ("reports", "change_testverdict"),
    # Core audit logs (view only)
    ("core", "view_auditlog"),
)

REVIEWER_PERMISSIONS: tuple[tuple[str, str], ...] = (
    ("accounts", "view_organization"),
    ("standards", "view_referencestandard"),
    ("instruments", "view_applicant"),
    ("instruments", "view_instrument"),
    ("instruments", "view_instrumentrange"),
    ("reports", "view_testreport"),
    ("reports", "approve_testreport"),
    ("reports", "reject_testreport"),
    ("reports", "view_reportreferencestandard"),
    ("reports", "view_testverdict"),
    ("core", "view_auditlog"),
)


def _resolve_permissions(specs: tuple[tuple[str, str], ...]) -> list[Permission]:
    perms: list[Permission] = []
    for app_label, codename in specs:
        perm = Permission.objects.filter(
            content_type__app_label=app_label,
            codename=codename,
        ).first()
        if perm is not None:
            perms.append(perm)
    return perms


@transaction.atomic
def sync_role_groups() -> dict[str, Group]:
    """Create or update the Admin, Tester, and Reviewer Django Groups."""
    admin_group, _ = Group.objects.get_or_create(name=ROLE_TO_GROUP[UserProfile.Role.ADMIN])
    tester_group, _ = Group.objects.get_or_create(name=ROLE_TO_GROUP[UserProfile.Role.TESTER])
    reviewer_group, _ = Group.objects.get_or_create(name=ROLE_TO_GROUP[UserProfile.Role.REVIEWER])

    # Admin gets all permissions on local apps + auth user/group management
    admin_perms = list(
        Permission.objects.filter(content_type__app_label__in=(*LOCAL_APP_LABELS, "auth"))
    )
    admin_group.permissions.set(admin_perms)

    # Tester gets explicit perms + all add/change/view/delete perms on r76_tests
    tester_perms = _resolve_permissions(TESTER_PERMISSIONS) + list(
        Permission.objects.filter(content_type__app_label="r76_tests")
    )
    tester_group.permissions.set(tester_perms)

    # Reviewer gets explicit view/approve/reject perms + view_* on r76_tests
    reviewer_perms = _resolve_permissions(REVIEWER_PERMISSIONS) + list(
        Permission.objects.filter(
            content_type__app_label="r76_tests",
            codename__startswith="view_",
        )
    )
    reviewer_group.permissions.set(reviewer_perms)

    return {
        UserProfile.Role.ADMIN: admin_group,
        UserProfile.Role.TESTER: tester_group,
        UserProfile.Role.REVIEWER: reviewer_group,
    }


@transaction.atomic
def assign_user_role(user, role: str, organization: Organization | None = None) -> Group:
    """Assign a user to the Django Group for ``role`` and keep UserProfile in sync."""
    if role not in ROLE_TO_GROUP:
        raise ValueError(f"Unsupported role: {role!r}")

    groups = sync_role_groups()
    role_group_names = list(ROLE_TO_GROUP.values())
    user.groups.remove(*Group.objects.filter(name__in=role_group_names))
    target_group = groups[role]
    user.groups.add(target_group)

    profile = getattr(user, "profile", None)
    if profile is not None:
        profile.role = role
        if organization is not None:
            profile.organization = organization
        profile.save(update_fields=["role", "organization"] if organization else ["role"])
    elif organization is not None:
        UserProfile.objects.create(user=user, organization=organization, role=role)

    return target_group


def user_has_role(user, *roles: str) -> bool:
    """Return True if ``user`` is superuser or belongs to any of the given role Groups."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    target_groups = [ROLE_TO_GROUP[r] for r in roles if r in ROLE_TO_GROUP]
    if not target_groups:
        return False
    return user.groups.filter(name__in=target_groups).exists()
