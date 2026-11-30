"""Authentication and Admin user/organization management views."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.contrib.auth import views as auth_views
from django.urls import reverse_lazy
from django.views.generic import ListView, UpdateView

from apps.accounts.forms import OrganizationForm
from apps.accounts.models import Organization
from apps.core.permissions import AdminRequiredMixin

User = get_user_model()


class AppLoginView(auth_views.LoginView):
    template_name = "registration/login.html"
    redirect_authenticated_user = True


class AppLogoutView(auth_views.LogoutView):
    pass


class UserManagementListView(AdminRequiredMixin, ListView):
    """Admin-only user and role overview."""

    model = User
    template_name = "accounts/user_list.html"
    context_object_name = "users"
    permission_required = ("auth.view_user",)

    def get_queryset(self):
        return User.objects.select_related("profile", "profile__organization").prefetch_related("groups").order_by("username")


class OrganizationListView(AdminRequiredMixin, ListView):
    model = Organization
    template_name = "accounts/organization_list.html"
    context_object_name = "organizations"
    permission_required = ("accounts.view_organization",)


class OrganizationUpdateView(AdminRequiredMixin, UpdateView):
    model = Organization
    form_class = OrganizationForm
    template_name = "accounts/organization_form.html"
    permission_required = ("accounts.change_organization",)
    success_url = reverse_lazy("accounts:organization_list")
