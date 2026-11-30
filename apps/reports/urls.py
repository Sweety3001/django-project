from __future__ import annotations

from django.urls import path

from apps.reports.views import (
    ReportApproveView,
    ReportCreateView,
    ReportDetailView,
    ReportDownloadPdfView,
    ReportHistoryView,
    ReportListView,
    ReportRejectView,
    ReportSubmitView,
    ReportUpdateView,
)

app_name = "reports"

urlpatterns = [
    path("", ReportListView.as_view(), name="list"),
    path("create/", ReportCreateView.as_view(), name="create"),
    path("<int:pk>/", ReportDetailView.as_view(), name="detail"),
    path("<int:pk>/pdf/", ReportDownloadPdfView.as_view(), name="download_pdf"),
    path("<int:pk>/history/", ReportHistoryView.as_view(), name="history"),
    path("<int:pk>/edit/", ReportUpdateView.as_view(), name="edit"),
    path("<int:pk>/submit/", ReportSubmitView.as_view(), name="submit"),
    path("<int:pk>/approve/", ReportApproveView.as_view(), name="approve"),
    path("<int:pk>/reject/", ReportRejectView.as_view(), name="reject"),
]
