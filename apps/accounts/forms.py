"""Forms for Laboratory Organization and Admin user/role management."""

from __future__ import annotations

from crispy_bootstrap5.bootstrap5 import FloatingField
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Column, Fieldset, Layout, Row
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from apps.accounts.models import Organization, UserProfile

User = get_user_model()


class OrganizationForm(forms.ModelForm):
    class Meta:
        model = Organization
        fields = ["name", "code", "accreditation_no", "address", "country", "logo", "is_active"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Fieldset(
                "Laboratory Identity",
                Row(
                    Column(FloatingField("name"), css_class="col-md-6"),
                    Column(FloatingField("code"), css_class="col-md-3"),
                    Column(FloatingField("accreditation_no"), css_class="col-md-3"),
                ),
                css_class="nawi-fieldset",
            ),
            Fieldset(
                "Address & Branding",
                Row(
                    Column(FloatingField("country"), css_class="col-md-4"),
                    Column("logo", css_class="col-md-4"),
                    Column("is_active", css_class="col-md-4 d-flex align-items-end"),
                ),
                "address",
                css_class="nawi-fieldset",
            ),
        )


class UserCreateForm(forms.ModelForm):
    """Admin-only form to create a local application user and assign RBAC role/organization."""

    role = forms.ChoiceField(choices=UserProfile.Role.choices, initial=UserProfile.Role.TESTER)
    organization = forms.ModelChoiceField(
        queryset=Organization.objects.filter(is_active=True).order_by("name"),
        empty_label=None,
    )
    designation = forms.CharField(max_length=120, required=False)
    password1 = forms.CharField(
        label="Initial password",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label="Confirm password",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Fieldset(
                "Account Identity",
                Row(
                    Column(FloatingField("username"), css_class="col-md-6"),
                    Column(FloatingField("email"), css_class="col-md-6"),
                ),
                Row(
                    Column(FloatingField("first_name"), css_class="col-md-6"),
                    Column(FloatingField("last_name"), css_class="col-md-6"),
                ),
                css_class="nawi-fieldset",
            ),
            Fieldset(
                "Laboratory Role & Profile",
                Row(
                    Column(FloatingField("role"), css_class="col-md-4"),
                    Column(FloatingField("organization"), css_class="col-md-4"),
                    Column(FloatingField("designation"), css_class="col-md-4"),
                ),
                css_class="nawi-fieldset",
            ),
            Fieldset(
                "Initial Credentials",
                Row(
                    Column("password1", css_class="col-md-6"),
                    Column("password2", css_class="col-md-6"),
                ),
                css_class="nawi-fieldset",
            ),
        )

    def clean(self):
        cleaned = super().clean()
        pw1 = cleaned.get("password1")
        pw2 = cleaned.get("password2")
        if pw1 and pw2 and pw1 != pw2:
            self.add_error("password2", "The two password fields did not match.")
            return cleaned
        if pw1:
            candidate = User(
                username=cleaned.get("username") or "",
                first_name=cleaned.get("first_name") or "",
                last_name=cleaned.get("last_name") or "",
                email=cleaned.get("email") or "",
            )
            try:
                validate_password(pw1, user=candidate)
            except ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned


class UserUpdateForm(forms.ModelForm):
    """Admin-only form to edit user profile, RBAC role, organization, and active state."""

    role = forms.ChoiceField(choices=UserProfile.Role.choices)
    organization = forms.ModelChoiceField(
        queryset=Organization.objects.order_by("name"),
        empty_label=None,
    )
    designation = forms.CharField(max_length=120, required=False)

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "is_active"]

    def __init__(self, *args, acting_user=None, **kwargs):
        self.acting_user = acting_user
        super().__init__(*args, **kwargs)
        profile = getattr(self.instance, "profile", None)
        if profile is not None:
            self.fields["role"].initial = profile.role
            self.fields["organization"].initial = profile.organization_id
            self.fields["designation"].initial = profile.designation
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Fieldset(
                "User Profile",
                Row(
                    Column(FloatingField("first_name"), css_class="col-md-4"),
                    Column(FloatingField("last_name"), css_class="col-md-4"),
                    Column(FloatingField("email"), css_class="col-md-4"),
                ),
                css_class="nawi-fieldset",
            ),
            Fieldset(
                "Role, Laboratory & Status",
                Row(
                    Column(FloatingField("role"), css_class="col-md-4"),
                    Column(FloatingField("organization"), css_class="col-md-4"),
                    Column(FloatingField("designation"), css_class="col-md-4"),
                ),
                "is_active",
                css_class="nawi-fieldset",
            ),
        )

    def clean(self):
        cleaned = super().clean()
        if self.acting_user is not None and self.instance.pk == self.acting_user.pk:
            if cleaned.get("is_active") is False:
                self.add_error("is_active", "You cannot deactivate your own account.")
            if cleaned.get("role") and cleaned.get("role") != UserProfile.Role.ADMIN:
                self.add_error("role", "You cannot demote your own account from Administrator.")
        return cleaned


class AdminPasswordResetForm(SetPasswordForm):
    """Admin-only password reset form validated with Django's configured password validators."""

