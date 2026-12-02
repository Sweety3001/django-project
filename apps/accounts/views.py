"""Authentication and Admin user/organization management views."""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth import views as auth_views
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, ListView, UpdateView

from apps.accounts.forms import (
    AdminPasswordResetForm,
    OrganizationForm,
    UserCreateForm,
    UserUpdateForm,
)
from apps.accounts.models import Organization, UserProfile
from apps.accounts.roles import assign_user_role
from apps.core.models import AuditLog
from apps.core.permissions import AdminRequiredMixin
from apps.core.views import FormFeedbackMixin

User = get_user_model()


def _actor_role_label(user) -> str:
    profile = getattr(user, "profile", None)
    if profile is not None:
        return profile.role
    return UserProfile.Role.ADMIN if user.is_superuser else "ADMIN"


def _write_user_audit(
    request,
    *,
    action: str,
    target_user,
    old_values: dict | None = None,
    new_values: dict | None = None,
) -> None:
    AuditLog.objects.create(
        actor=request.user,
        actor_role=_actor_role_label(request.user),
        action=action,
        target_model="auth.User",
        target_id=str(target_user.pk),
        old_values=old_values,
        new_values=new_values,
        source_ip=request.META.get("REMOTE_ADDR"),
    )


class AppLoginView(auth_views.LoginView):
    template_name = "registration/login.html"
    redirect_authenticated_user = True


class AppLogoutView(auth_views.LogoutView):
    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        if request.method == "POST":
            messages.info(request, "You have been signed out.")
        return response


class UserManagementListView(AdminRequiredMixin, ListView):
    """Admin-only user and role overview."""

    model = User
    template_name = "accounts/user_list.html"
    context_object_name = "users"
    permission_required = ("auth.view_user",)
    paginate_by = 20

    def get_queryset(self):
        qs = (
            User.objects.select_related("profile", "profile__organization")
            .prefetch_related("groups")
            .order_by("username")
        )
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(
                Q(username__icontains=q)
                | Q(first_name__icontains=q)
                | Q(last_name__icontains=q)
                | Q(email__icontains=q)
                | Q(profile__organization__name__icontains=q)
            )
        status = self.request.GET.get("status", "").strip()
        if status == "active":
            qs = qs.filter(is_active=True)
        elif status == "inactive":
            qs = qs.filter(is_active=False)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        q_params = self.request.GET.copy()
        q_params.pop("page", None)
        ctx["search_query"] = self.request.GET.get("q", "").strip()
        ctx["selected_status"] = self.request.GET.get("status", "").strip()
        ctx["page_querystring"] = q_params.urlencode()
        ctx["has_active_filters"] = bool(ctx["search_query"] or ctx["selected_status"])
        return ctx


class UserCreateView(AdminRequiredMixin, CreateView):
    """Admin-only view to create a new local user, profile, and RBAC group membership."""

    model = User
    form_class = UserCreateForm
    template_name = "accounts/user_form.html"
    permission_required = ("auth.add_user",)
    success_url = reverse_lazy("accounts:user_list")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["is_create"] = True
        return ctx

    def form_invalid(self, form):
        messages.error(self.request, "Please fix the highlighted fields.")
        return super().form_invalid(form)

    def form_valid(self, form):
        with transaction.atomic():
            user = form.save(commit=False)
            user.set_password(form.cleaned_data["password1"])
            user.is_staff = False
            user.is_superuser = False
            user.save()

            role = form.cleaned_data["role"]
            org = form.cleaned_data["organization"]
            designation = (form.cleaned_data.get("designation") or "").strip()

            assign_user_role(user, role, organization=org)
            user.profile.designation = designation
            user.profile.save(update_fields=["designation"])
            self.object = user

            _write_user_audit(
                self.request,
                action="USER_CREATE",
                target_user=user,
                new_values={
                    "username": user.username,
                    "first_name": user.first_name,
                    "last_name": user.last_name,
                    "email": user.email,
                    "role": role,
                    "organization": org.code,
                    "designation": designation,
                    "is_active": user.is_active,
                },
            )

        messages.success(self.request, f"User '{user.username}' created successfully.")
        return redirect(self.get_success_url())


class UserUpdateView(AdminRequiredMixin, UpdateView):
    """Admin-only view to edit user profile, RBAC role, organization, and active flag."""

    model = User
    form_class = UserUpdateForm
    template_name = "accounts/user_form.html"
    context_object_name = "target_user"
    permission_required = ("auth.change_user",)
    success_url = reverse_lazy("accounts:user_list")

    def get_queryset(self):
        return User.objects.select_related("profile", "profile__organization")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["acting_user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["is_create"] = False
        return ctx

    def form_invalid(self, form):
        messages.error(self.request, "Please fix the highlighted fields.")
        return super().form_invalid(form)

    def form_valid(self, form):
        with transaction.atomic():
            # Query pre-save DB state directly because ModelForm validation mutates self.object in memory
            previous = User.objects.select_related("profile", "profile__organization").get(
                pk=self.object.pk
            )
            prev_profile = getattr(previous, "profile", None)
            old_role = prev_profile.role if prev_profile else None
            old_org = prev_profile.organization.code if prev_profile else None
            old_designation = prev_profile.designation if prev_profile else ""
            old_is_active = previous.is_active

            updated_user = form.save(commit=False)
            updated_user.save(update_fields=["first_name", "last_name", "email", "is_active"])

            new_role = form.cleaned_data["role"]
            new_org = form.cleaned_data["organization"]
            new_designation = (form.cleaned_data.get("designation") or "").strip()

            assign_user_role(updated_user, new_role, organization=new_org)
            profile = updated_user.profile
            profile.designation = new_designation
            profile.save(update_fields=["designation"])

            if old_role != new_role:
                _write_user_audit(
                    self.request,
                    action="USER_ROLE_CHANGE",
                    target_user=updated_user,
                    old_values={"role": old_role},
                    new_values={"role": new_role},
                )
            if old_is_active and not updated_user.is_active:
                _write_user_audit(
                    self.request,
                    action="USER_DEACTIVATE",
                    target_user=updated_user,
                    old_values={"is_active": True},
                    new_values={"is_active": False},
                )
            elif (
                (not old_is_active and updated_user.is_active)
                or old_org != new_org.code
                or old_designation != new_designation
            ):
                _write_user_audit(
                    self.request,
                    action="USER_UPDATE",
                    target_user=updated_user,
                    old_values={
                        "organization": old_org,
                        "designation": old_designation,
                        "is_active": old_is_active,
                    },
                    new_values={
                        "organization": new_org.code,
                        "designation": new_designation,
                        "is_active": updated_user.is_active,
                    },
                )

        messages.success(self.request, f"User '{updated_user.username}' updated successfully.")
        return redirect(self.get_success_url())


class UserPasswordResetView(AdminRequiredMixin, View):
    """Admin-only view to set a new password for an existing user."""

    permission_required = ("auth.change_user",)
    template_name = "accounts/user_password_form.html"

    def get(self, request, pk: int):
        target_user = get_object_or_404(User, pk=pk)
        form = AdminPasswordResetForm(user=target_user)
        return render(request, self.template_name, {"form": form, "target_user": target_user})

    def post(self, request, pk: int):
        target_user = get_object_or_404(User, pk=pk)
        form = AdminPasswordResetForm(user=target_user, data=request.POST)
        if form.is_valid():
            with transaction.atomic():
                form.save()
                _write_user_audit(
                    request,
                    action="USER_PASSWORD_RESET",
                    target_user=target_user,
                    new_values={"username": target_user.username, "password_reset": True},
                )
            messages.success(request, f"Password reset for user '{target_user.username}'.")
            return redirect("accounts:user_list")
        messages.error(request, "Please fix the highlighted fields.")
        return render(request, self.template_name, {"form": form, "target_user": target_user})


class OrganizationListView(AdminRequiredMixin, ListView):
    model = Organization
    template_name = "accounts/organization_list.html"
    context_object_name = "organizations"
    permission_required = ("accounts.view_organization",)
    paginate_by = 20

    def get_queryset(self):
        qs = super().get_queryset().order_by("name")
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(
                Q(name__icontains=q) | Q(code__icontains=q) | Q(accreditation_no__icontains=q)
            )
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        q_params = self.request.GET.copy()
        q_params.pop("page", None)
        ctx["search_query"] = self.request.GET.get("q", "").strip()
        ctx["page_querystring"] = q_params.urlencode()
        ctx["has_active_filters"] = bool(ctx["search_query"])
        return ctx


class OrganizationUpdateView(FormFeedbackMixin, AdminRequiredMixin, UpdateView):
    model = Organization
    form_class = OrganizationForm
    template_name = "accounts/organization_form.html"
    permission_required = ("accounts.change_organization",)
    success_url = reverse_lazy("accounts:organization_list")
    success_message = "Laboratory details updated."
