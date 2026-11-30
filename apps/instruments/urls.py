from __future__ import annotations

from django.urls import path

from apps.instruments.views import (
    ApplicantCreateView,
    ApplicantListView,
    ApplicantUpdateView,
    InstrumentCreateView,
    InstrumentDetailView,
    InstrumentListView,
    InstrumentUpdateView,
)

app_name = "instruments"

urlpatterns = [
    path("", InstrumentListView.as_view(), name="list"),
    path("create/", InstrumentCreateView.as_view(), name="create"),
    path("<int:pk>/", InstrumentDetailView.as_view(), name="detail"),
    path("<int:pk>/edit/", InstrumentUpdateView.as_view(), name="edit"),
    path("applicants/", ApplicantListView.as_view(), name="applicant_list"),
    path("applicants/create/", ApplicantCreateView.as_view(), name="applicant_create"),
    path("applicants/<int:pk>/edit/", ApplicantUpdateView.as_view(), name="applicant_edit"),
]
