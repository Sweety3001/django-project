from __future__ import annotations

from django.urls import path

from apps.standards.views import (
    ReferenceStandardCreateView,
    ReferenceStandardDetailView,
    ReferenceStandardListView,
    ReferenceStandardUpdateView,
)

app_name = "standards"

urlpatterns = [
    path("", ReferenceStandardListView.as_view(), name="list"),
    path("create/", ReferenceStandardCreateView.as_view(), name="create"),
    path("<int:pk>/", ReferenceStandardDetailView.as_view(), name="detail"),
    path("<int:pk>/edit/", ReferenceStandardUpdateView.as_view(), name="edit"),
]
