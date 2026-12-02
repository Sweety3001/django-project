"""Shared view mixins for UI feedback messages."""

from __future__ import annotations

from django.contrib import messages


class FormFeedbackMixin:
    """Emit concise flash messages on form validation success and failure."""

    success_message: str = ""

    def get_success_message(self, form) -> str:
        return self.success_message

    def form_valid(self, form):
        response = super().form_valid(form)
        msg = self.get_success_message(form)
        if msg:
            messages.success(self.request, msg)
        return response

    def form_invalid(self, form):
        messages.error(self.request, "Please fix the highlighted fields.")
        return super().form_invalid(form)
