from __future__ import annotations

from django.urls import path

from apps.accounts.views import (
    AppLoginView,
    AppLogoutView,
    OrganizationListView,
    OrganizationUpdateView,
    UserCreateView,
    UserManagementListView,
    UserPasswordResetView,
    UserUpdateView,
)

app_name = "accounts"

urlpatterns = [
    path("login/", AppLoginView.as_view(), name="login"),
    path("logout/", AppLogoutView.as_view(), name="logout"),
    path("users/", UserManagementListView.as_view(), name="user_list"),
    path("users/create/", UserCreateView.as_view(), name="user_create"),
    path("users/<int:pk>/edit/", UserUpdateView.as_view(), name="user_edit"),
    path("users/<int:pk>/password/", UserPasswordResetView.as_view(), name="user_password_reset"),
    path("organizations/", OrganizationListView.as_view(), name="organization_list"),
    path("organizations/<int:pk>/edit/", OrganizationUpdateView.as_view(), name="organization_edit"),
]
