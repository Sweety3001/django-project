"""Management command to synchronize OIML RBAC Django groups and permissions."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.accounts.roles import sync_role_groups


class Command(BaseCommand):
    help = "Create or update Admin, Tester, and Reviewer Django groups and permissions."

    def handle(self, *args, **options):
        groups = sync_role_groups()
        for role, grp in groups.items():
            self.stdout.write(
                self.style.SUCCESS(f"Synced group '{grp.name}' ({role}): {grp.permissions.count()} permissions")
            )
