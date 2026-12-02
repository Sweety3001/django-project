"""Class-based views for NAWI instruments and applicants."""

from __future__ import annotations

from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.urls import reverse_lazy
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.core.models import AccuracyClass
from apps.core.permissions import RolePermissionMixin, TesterRequiredMixin
from apps.core.views import FormFeedbackMixin
from apps.instruments.forms import ApplicantForm, InstrumentForm, InstrumentRangeFormSet
from apps.instruments.models import Applicant, Instrument


class InstrumentListView(RolePermissionMixin, ListView):
    model = Instrument
    template_name = "instruments/instrument_list.html"
    context_object_name = "instruments"
    permission_required = ("instruments.view_instrument",)
    paginate_by = 25

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get("q", "").strip()
        acc_class = self.request.GET.get("accuracy_class", "").strip()
        if q:
            qs = qs.filter(
                Q(make__icontains=q)
                | Q(model_name__icontains=q)
                | Q(serial_no__icontains=q)
                | Q(type_approval_no__icontains=q)
            )
        if acc_class:
            qs = qs.filter(accuracy_class=acc_class)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        q_params = self.request.GET.copy()
        q_params.pop("page", None)
        ctx["accuracy_classes"] = AccuracyClass.choices
        ctx["selected_class"] = self.request.GET.get("accuracy_class", "")
        ctx["search_query"] = self.request.GET.get("q", "").strip()
        ctx["page_querystring"] = q_params.urlencode()
        ctx["has_active_filters"] = bool(ctx["selected_class"] or ctx["search_query"])
        return ctx


class InstrumentDetailView(RolePermissionMixin, DetailView):
    model = Instrument
    template_name = "instruments/instrument_detail.html"
    context_object_name = "instrument"
    permission_required = ("instruments.view_instrument",)

    def get_queryset(self):
        return super().get_queryset().prefetch_related("ranges")


class _InstrumentRangeFormsetMixin:
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if "range_formset" not in ctx:
            if self.request.POST:
                ctx["range_formset"] = InstrumentRangeFormSet(
                    self.request.POST, instance=getattr(self, "object", None)
                )
            else:
                ctx["range_formset"] = InstrumentRangeFormSet(instance=getattr(self, "object", None))
        return ctx

    def form_valid(self, form):
        with transaction.atomic():
            self.object = form.save()
            range_formset = InstrumentRangeFormSet(self.request.POST, instance=self.object)
            if not range_formset.is_valid():
                transaction.set_rollback(True)
                messages.error(self.request, "Please fix the highlighted fields.")
                return self.render_to_response(
                    self.get_context_data(form=form, range_formset=range_formset)
                )
            range_formset.save()
        if getattr(self, "success_message", ""):
            messages.success(self.request, self.success_message)
        return HttpResponseRedirect(self.get_success_url())

    def form_invalid(self, form):
        messages.error(self.request, "Please fix the highlighted fields.")
        return super().form_invalid(form)


class InstrumentCreateView(TesterRequiredMixin, _InstrumentRangeFormsetMixin, CreateView):
    model = Instrument
    form_class = InstrumentForm
    template_name = "instruments/instrument_form.html"
    permission_required = ("instruments.add_instrument",)
    success_message = "Instrument created."

    def get_success_url(self):
        return reverse_lazy("instruments:detail", kwargs={"pk": self.object.pk})


class InstrumentUpdateView(TesterRequiredMixin, _InstrumentRangeFormsetMixin, UpdateView):
    model = Instrument
    form_class = InstrumentForm
    template_name = "instruments/instrument_form.html"
    permission_required = ("instruments.change_instrument",)
    success_message = "Instrument updated."

    def get_success_url(self):
        return reverse_lazy("instruments:detail", kwargs={"pk": self.object.pk})


class ApplicantListView(RolePermissionMixin, ListView):
    model = Applicant
    template_name = "instruments/applicant_list.html"
    context_object_name = "applicants"
    permission_required = ("instruments.view_applicant",)
    paginate_by = 20

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(
                Q(name__icontains=q) | Q(contact_person__icontains=q) | Q(email__icontains=q)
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


class ApplicantCreateView(FormFeedbackMixin, TesterRequiredMixin, CreateView):
    model = Applicant
    form_class = ApplicantForm
    template_name = "instruments/applicant_form.html"
    permission_required = ("instruments.add_applicant",)
    success_url = reverse_lazy("instruments:applicant_list")
    success_message = "Applicant created."


class ApplicantUpdateView(FormFeedbackMixin, TesterRequiredMixin, UpdateView):
    model = Applicant
    form_class = ApplicantForm
    template_name = "instruments/applicant_form.html"
    permission_required = ("instruments.change_applicant",)
    success_url = reverse_lazy("instruments:applicant_list")
    success_message = "Applicant updated."
