"""Django admin configuration for laboratory organizations and user profiles."""

from __future__ import annotations

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from apps.accounts.models import Organization, UserProfile


class UserProfileInline(admin.TabularInline):
    model = UserProfile
    extra = 0
    autocomplete_fields = ("user",)


@admin.register(Organization)
class OrganizationAdmin(SimpleHistoryAdmin):
    list_display = ("code", "name", "accreditation_no", "country", "is_active", "created_at")
    list_filter = ("is_active", "country")
    search_fields = ("name", "code", "accreditation_no", "country")
    readonly_fields = ("created_at",)
    inlines = (UserProfileInline,)


@admin.register(UserProfile)
class UserProfileAdmin(SimpleHistoryAdmin):
    list_display = ("user", "organization", "role", "designation")
    list_filter = ("role", "organization")
    search_fields = ("user__username", "user__email", "organization__name", "organization__code", "designation")
    autocomplete_fields = ("user", "organization")
