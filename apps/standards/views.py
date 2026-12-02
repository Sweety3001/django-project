"""Class-based views for calibrated reference standard weight sets."""

from __future__ import annotations

from datetime import timedelta
from django.db.models import Q
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.core.permissions import AdminRequiredMixin, RolePermissionMixin
from apps.core.views import FormFeedbackMixin
from apps.standards.forms import ReferenceStandardForm
from apps.standards.models import ReferenceStandard


class ReferenceStandardListView(RolePermissionMixin, ListView):
    model = ReferenceStandard
    template_name = "standards/standard_list.html"
    context_object_name = "standards"
    permission_required = ("standards.view_referencestandard",)
    paginate_by = 25

    def get_queryset(self):
        qs = super().get_queryset().select_related("organization")
        q = self.request.GET.get("q", "").strip()
        weight_class = self.request.GET.get("weight_class", "").strip()
        status = self.request.GET.get("status", "").strip()
        today = timezone.localdate()

        if q:
            qs = qs.filter(
                Q(identifier__icontains=q)
                | Q(description__icontains=q)
                | Q(certificate_no__icontains=q)
            )
        if weight_class:
            qs = qs.filter(weight_class=weight_class)
        if status == "expired":
            qs = qs.filter(expiry_date__lt=today)
        elif status == "expiring":
            qs = qs.filter(expiry_date__gte=today, expiry_date__lte=today + timedelta(days=30))
        elif status == "valid":
            qs = qs.filter(expiry_date__gte=today)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        today = timezone.localdate()
        q_params = self.request.GET.copy()
        q_params.pop("page", None)
        ctx["today"] = today
        ctx["expiring_soon_date"] = today + timedelta(days=30)
        ctx["weight_classes"] = ReferenceStandard.WeightClass.choices
        ctx["selected_class"] = self.request.GET.get("weight_class", "")
        ctx["selected_status"] = self.request.GET.get("status", "")
        ctx["search_query"] = self.request.GET.get("q", "").strip()
        ctx["page_querystring"] = q_params.urlencode()
        ctx["has_active_filters"] = bool(
            ctx["selected_class"] or ctx["selected_status"] or ctx["search_query"]
        )
        return ctx


class ReferenceStandardDetailView(RolePermissionMixin, DetailView):
    model = ReferenceStandard
    template_name = "standards/standard_detail.html"
    context_object_name = "standard"
    permission_required = ("standards.view_referencestandard",)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        today = timezone.localdate()
        expiring_soon_date = today + timedelta(days=30)
        ctx["today"] = today
        ctx["expiring_soon_date"] = expiring_soon_date
        ctx["is_expired"] = self.object.is_expired_on(today)
        ctx["is_expiring_soon"] = (not ctx["is_expired"]) and (self.object.expiry_date <= expiring_soon_date)
        return ctx


class ReferenceStandardCreateView(FormFeedbackMixin, AdminRequiredMixin, CreateView):
    model = ReferenceStandard
    form_class = ReferenceStandardForm
    template_name = "standards/standard_form.html"
    permission_required = ("standards.add_referencestandard",)
    success_message = "Reference weight set created."

    def get_success_url(self):
        return reverse_lazy("standards:detail", kwargs={"pk": self.object.pk})


class ReferenceStandardUpdateView(FormFeedbackMixin, AdminRequiredMixin, UpdateView):
    model = ReferenceStandard
    form_class = ReferenceStandardForm
    template_name = "standards/standard_form.html"
    permission_required = ("standards.change_referencestandard",)
    success_message = "Reference weight set updated."

    def get_success_url(self):
        return reverse_lazy("standards:detail", kwargs={"pk": self.object.pk})
