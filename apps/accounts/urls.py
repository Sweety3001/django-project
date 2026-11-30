from __future__ import annotations

from django.urls import path

from apps.accounts.views import (
    AppLoginView,
    AppLogoutView,
    OrganizationListView,
    OrganizationUpdateView,
    UserManagementListView,
)

app_name = "accounts"

urlpatterns = [
    path("login/", AppLoginView.as_view(), name="login"),
    path("logout/", AppLogoutView.as_view(), name="logout"),
    path("users/", UserManagementListView.as_view(), name="user_list"),
    path("organizations/", OrganizationListView.as_view(), name="organization_list"),
    path("organizations/<int:pk>/edit/", OrganizationUpdateView.as_view(), name="organization_edit"),
]
