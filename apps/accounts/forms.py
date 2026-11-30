"""Forms for Laboratory Organization management (with validated logo upload)."""

from __future__ import annotations

from django import forms

from apps.accounts.models import Organization


class OrganizationForm(forms.ModelForm):
    class Meta:
        model = Organization
        fields = ["name", "code", "accreditation_no", "address", "country", "logo", "is_active"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}
