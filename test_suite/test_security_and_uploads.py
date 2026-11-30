"""Tests for deployment security settings, CSRF, view permissions audit, and file uploads."""

from __future__ import annotations

import io
import os
import re
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.checks import Warning as CheckWarning
from django.core.checks.security.base import check_sts, check_ssl_redirect, check_secret_key
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver, reverse
from PIL import Image

from apps.accounts.models import Organization, UserProfile
from apps.accounts.roles import assign_user_role, sync_role_groups
from apps.core.permissions import RolePermissionMixin
from apps.core.validators import (
    MAX_IMAGE_SIZE_BYTES,
    MAX_PDF_SIZE_BYTES,
    SafeUploadPath,
    validate_image_upload,
    validate_pdf_upload,
)

User = get_user_model()


def _iter_url_patterns(urlpatterns, prefix=""):
    for entry in urlpatterns:
        if isinstance(entry, URLResolver):
            yield from _iter_url_patterns(entry.url_patterns, prefix + str(entry.pattern))
        elif isinstance(entry, URLPattern):
            yield prefix + str(entry.pattern), entry


def _make_valid_png_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (32, 32), color=(20, 90, 160))
    img.save(buf, format="PNG")
    return buf.getvalue()


class TestSecurityAndCSRFSettings:
    def test_cookie_and_header_hardening_configured(self):
        assert settings.SESSION_COOKIE_HTTPONLY is True
        assert settings.SESSION_COOKIE_SAMESITE == "Lax"
        assert settings.CSRF_COOKIE_HTTPONLY is True
        assert settings.CSRF_COOKIE_SAMESITE == "Lax"
        assert settings.SECURE_CONTENT_TYPE_NOSNIFF is True
        assert settings.SECURE_REFERRER_POLICY == "same-origin"
        assert settings.X_FRAME_OPTIONS == "DENY"
        assert "django.middleware.csrf.CsrfViewMiddleware" in settings.MIDDLEWARE

    def test_production_deployment_checks_clean_when_debug_false(self, settings):
        settings.DEBUG = False
        settings.ALLOWED_HOSTS = ["reports.example.com"]
        settings.SECURE_HSTS_SECONDS = 31536000
        settings.SECURE_HSTS_INCLUDE_SUBDOMAINS = True
        settings.SECURE_HSTS_PRELOAD = True
        settings.SECURE_SSL_REDIRECT = True
        settings.SESSION_COOKIE_SECURE = True
        settings.CSRF_COOKIE_SECURE = True

        from django.core.checks.registry import registry

        issues = registry.run_checks(tags=["security"], include_deployment_checks=True)
        errors_and_warnings = [i for i in issues if isinstance(i, CheckWarning) or i.is_serious()]
        assert errors_and_warnings == []

    @pytest.mark.django_db
    def test_csrf_enforced_on_post_views(self):
        csrf_client = Client(enforce_csrf_checks=True)
        resp = csrf_client.post(reverse("accounts:login"), {"username": "x", "password": "y"})
        assert resp.status_code == 403

    def test_missing_secret_key_message_points_to_env_example(self, monkeypatch):
        from django.core.exceptions import ImproperlyConfigured
        from nawi_reports.settings import get_env

        monkeypatch.delenv("DJANGO_SECRET_KEY", raising=False)
        with pytest.raises(ImproperlyConfigured, match=r"copy \.env\.example to \.env and set it"):
            get_env("DJANGO_SECRET_KEY")


@pytest.mark.django_db
class TestAllViewsHavePermissionChecks:
    PUBLIC_ALLOWLIST = {"home", "accounts:login", "accounts:logout"}

    def test_every_non_admin_route_requires_role_permission_mixin_and_redirects_anonymous(self, client):
        resolver = get_resolver()
        checked_routes = 0

        for route, pattern in _iter_url_patterns(resolver.url_patterns):
            if route.startswith("admin/") or route.startswith("media/"):
                continue
            view_name = pattern.lookup_str
            full_name = pattern.name
            if full_name in ("login", "logout", "home"):
                continue

            cbv = getattr(pattern.callback, "view_class", None)
            assert cbv is not None, f"Route {route} ({view_name}) must use a class-based view"
            assert issubclass(cbv, RolePermissionMixin), (
                f"View {cbv.__name__} on route '{route}' does not inherit RolePermissionMixin"
            )
            has_perm_or_role = bool(getattr(cbv, "permission_required", None)) or bool(
                getattr(cbv, "required_roles", None)
            )
            assert has_perm_or_role, f"View {cbv.__name__} lacks permission_required / required_roles"

            # Replace path converters with dummy IDs and verify anonymous requests are redirected to login
            concrete_path = "/" + re.sub(r"<[^>]+>", "1", route).lstrip("/")
            resp = client.get(concrete_path)
            assert resp.status_code == 302, f"Anonymous GET {concrete_path} returned {resp.status_code}, expected 302"
            assert reverse("accounts:login") in resp["Location"]
            checked_routes += 1

        assert checked_routes >= 20


@pytest.mark.django_db
class TestFileUploadValidation:
    def test_image_upload_validator_accepts_valid_png_and_rejects_bad_files(self):
        good_png = SimpleUploadedFile("lab_logo.png", _make_valid_png_bytes(), content_type="image/png")
        validate_image_upload(good_png)

        # Reject SVG (potential XSS vector)
        svg = SimpleUploadedFile("evil.svg", b"<svg onload=alert(1)></svg>", content_type="image/svg+xml")
        with pytest.raises(ValidationError, match="Unsupported image file extension"):
            validate_image_upload(svg)

        # Reject spoofed extension (HTML content renamed to .png)
        spoofed = SimpleUploadedFile("fake.png", b"<html><script>alert(1)</script></html>", content_type="image/png")
        with pytest.raises(ValidationError, match="not a valid image"):
            validate_image_upload(spoofed)

        # Reject empty file
        empty = SimpleUploadedFile("empty.png", b"", content_type="image/png")
        with pytest.raises(ValidationError, match="cannot be empty"):
            validate_image_upload(empty)

        # Reject oversized file (> 2 MB)
        oversized = SimpleUploadedFile("big.png", b"x" * (MAX_IMAGE_SIZE_BYTES + 1), content_type="image/png")
        with pytest.raises(ValidationError, match="exceeds maximum size"):
            validate_image_upload(oversized)

    def test_pdf_upload_validator_accepts_pdf_and_rejects_spoofed_or_oversized(self):
        valid_pdf = SimpleUploadedFile("report.pdf", b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n", content_type="application/pdf")
        validate_pdf_upload(valid_pdf)

        wrong_ext = SimpleUploadedFile("report.exe", b"%PDF-1.7", content_type="application/octet-stream")
        with pytest.raises(ValidationError, match="Unsupported PDF file extension"):
            validate_pdf_upload(wrong_ext)

        spoofed_pdf = SimpleUploadedFile("report.pdf", b"MZ\x90\x00not a pdf", content_type="application/pdf")
        with pytest.raises(ValidationError, match="PDF signature"):
            validate_pdf_upload(spoofed_pdf)

        oversized_pdf = SimpleUploadedFile("huge.pdf", b"%PDF-" + b"0" * MAX_PDF_SIZE_BYTES, content_type="application/pdf")
        with pytest.raises(ValidationError, match="exceeds maximum size"):
            validate_pdf_upload(oversized_pdf)

    def test_safe_upload_path_sanitizes_traversal_filenames(self):
        pather = SafeUploadPath("org_logos")
        generated = pather(None, "../../evil/../../../passwd.PNG")
        assert generated.startswith("org_logos/")
        assert generated.endswith(".png")
        assert ".." not in generated
        assert "passwd" not in generated

    def test_organization_logo_upload_view_permissions_and_validation(self, client, settings, tmp_path):
        settings.MEDIA_ROOT = tmp_path
        sync_role_groups()
        org = Organization.objects.create(name="Upload Lab", code="ULAB-1", address="Addr", country="India")
        tester = User.objects.create_user(username="up_tester", password="pw")
        admin_user = User.objects.create_user(username="up_admin", password="pw")
        assign_user_role(tester, UserProfile.Role.TESTER, organization=org)
        assign_user_role(admin_user, UserProfile.Role.ADMIN, organization=org)

        # Tester blocked (403)
        client.force_login(tester)
        assert client.get(reverse("accounts:organization_edit", args=[org.pk])).status_code == 403

        # Admin rejected on spoofed image upload
        client.force_login(admin_user)
        bad_logo = SimpleUploadedFile("bad.png", b"not-a-real-png", content_type="image/png")
        bad_resp = client.post(
            reverse("accounts:organization_edit", args=[org.pk]),
            {
                "name": org.name,
                "code": org.code,
                "address": org.address,
                "country": org.country,
                "is_active": "on",
                "logo": bad_logo,
            },
        )
        assert bad_resp.status_code == 200
        org.refresh_from_db()
        assert not org.logo

        # Admin succeeds on valid PNG upload with randomized safe filename
        good_logo = SimpleUploadedFile("../../my logo.png", _make_valid_png_bytes(), content_type="image/png")
        ok_resp = client.post(
            reverse("accounts:organization_edit", args=[org.pk]),
            {
                "name": org.name,
                "code": org.code,
                "address": org.address,
                "country": org.country,
                "is_active": "on",
                "logo": good_logo,
            },
        )
        assert ok_resp.status_code == 302
        org.refresh_from_db()
        assert org.logo.name.startswith("org_logos/")
        assert "my logo" not in org.logo.name
        assert (Path(tmp_path) / org.logo.name).exists()
