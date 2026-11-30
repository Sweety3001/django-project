"""Django admin configuration for core audit logs."""

from __future__ import annotations

from django.contrib import admin

from apps.core.models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "target_model", "target_id", "actor", "actor_role", "report")
    list_filter = ("action", "actor_role", "target_model", "created_at")
    search_fields = ("target_model", "target_id", "actor__username", "report__report_no", "reason")
    readonly_fields = (
        "report",
        "actor",
        "actor_role",
        "action",
        "target_model",
        "target_id",
        "old_values",
        "new_values",
        "reason",
        "source_ip",
        "created_at",
    )
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
