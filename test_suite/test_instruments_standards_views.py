"""Tests for Instruments, Applicants, and Reference Standards CBVs, forms, and OIML validation."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.accounts.models import Organization, UserProfile
from apps.accounts.roles import assign_user_role, sync_role_groups
from apps.core.models import AccuracyClass, MassUnit
from apps.instruments.models import Applicant, Instrument
from apps.standards.models import ReferenceStandard

User = get_user_model()


@pytest.fixture
def view_env(db):
    sync_role_groups()
    org = Organization.objects.create(name="Test Lab", code="TL-01", address="1 Lab St", country="India")
    tester = User.objects.create_user(username="inst_tester", password="pw")
    reviewer = User.objects.create_user(username="inst_reviewer", password="pw")
    admin_user = User.objects.create_user(username="inst_admin", password="pw")

    assign_user_role(tester, UserProfile.Role.TESTER, organization=org)
    assign_user_role(reviewer, UserProfile.Role.REVIEWER, organization=org)
    assign_user_role(admin_user, UserProfile.Role.ADMIN, organization=org)

    return {
        "org": org,
        "tester": tester,
        "reviewer": reviewer,
        "admin_user": admin_user,
    }


def _management_data(prefix: str = "ranges", total: int = 0, initial: int = 0) -> dict[str, str]:
    return {
        f"{prefix}-TOTAL_FORMS": str(total),
        f"{prefix}-INITIAL_FORMS": str(initial),
        f"{prefix}-MIN_NUM_FORMS": "0",
        f"{prefix}-MAX_NUM_FORMS": "1000",
    }


@pytest.mark.django_db
class TestInstrumentViewsAndValidation:
    def test_anonymous_redirects_to_login(self, client):
        for name in ("instruments:list", "instruments:create", "instruments:applicant_list"):
            resp = client.get(reverse(name))
            assert resp.status_code == 302
            assert reverse("accounts:login") in resp["Location"]

    def test_tester_creates_valid_instrument_auto_computing_n(self, client, view_env):
        client.force_login(view_env["tester"])
        assert client.get(reverse("instruments:create")).status_code == 200

        payload = {
            "make": "Sartorius",
            "model_name": "Secura224",
            "serial_no": "SEC-100",
            "type_approval_no": "OIML-R76-001",
            "accuracy_class": AccuracyClass.CLASS_I,
            "indication_type": Instrument.IndicationType.DIGITAL,
            "range_mode": Instrument.RangeMode.SINGLE,
            "has_auxiliary_device": "on",
            "unit": MassUnit.G,
            "max_capacity": "220",
            "min_capacity": "0.01",
            "d": "0.0001",
            "e": "0.001",
            "n": "",  # Auto-compute 220 / 0.001 = 220000
            "temp_min_c": "10.00",
            "temp_max_c": "30.00",
            "power_type": Instrument.PowerType.AC_MAINS,
            "support_points_count": "4",
            "declared_warmup_min": "30",
            **_management_data(),
        }
        resp = client.post(reverse("instruments:create"), payload)
        assert resp.status_code == 302
        inst = Instrument.objects.get(serial_no="SEC-100")
        assert inst.n == 220_000
        assert client.get(reverse("instruments:detail", args=[inst.pk])).status_code == 200

    def test_invalid_n_e_d_and_class_rejected_in_instrument_form(self, client, view_env):
        client.force_login(view_env["tester"])
        # Class III with n = 15000 (> 10000), e != d without aux device, and Min = 0.5 (< 20*0.05)
        bad_payload = {
            "make": "Acme",
            "model_name": "BadScale",
            "serial_no": "BAD-01",
            "accuracy_class": AccuracyClass.CLASS_III,
            "indication_type": Instrument.IndicationType.DIGITAL,
            "range_mode": Instrument.RangeMode.SINGLE,
            "unit": MassUnit.KG,
            "max_capacity": "750",
            "min_capacity": "0.5",
            "d": "0.02",
            "e": "0.05",
            "n": "15000",
            "temp_min_c": "-10.00",
            "temp_max_c": "40.00",
            "power_type": Instrument.PowerType.AC_MAINS,
            "support_points_count": "4",
            "declared_warmup_min": "30",
            **_management_data(),
        }
        resp = client.post(reverse("instruments:create"), bad_payload)
        assert resp.status_code == 200
        assert not Instrument.objects.filter(serial_no="BAD-01").exists()
        content = resp.content.decode()
        assert "OIML Parameter Validation Failed" in content
        assert "must equal d" in content
        assert "n &lt;= 10000" in content or "n <= 10000" in content

    def test_invalid_inline_range_rolls_back_instrument_creation(self, client, view_env):
        client.force_login(view_env["tester"])
        payload = {
            "make": "Mettler",
            "model_name": "MultiRangeX",
            "serial_no": "MR-ROLLBACK",
            "accuracy_class": AccuracyClass.CLASS_III,
            "indication_type": Instrument.IndicationType.DIGITAL,
            "range_mode": Instrument.RangeMode.MULTIPLE_RANGE,
            "unit": MassUnit.KG,
            "max_capacity": "150",
            "min_capacity": "1",
            "d": "0.05",
            "e": "0.05",
            "n": "3000",
            "temp_min_c": "-10.00",
            "temp_max_c": "40.00",
            "power_type": Instrument.PowerType.AC_MAINS,
            "support_points_count": "4",
            "declared_warmup_min": "30",
            **_management_data(total=1, initial=0),
            "ranges-0-range_index": "1",
            "ranges-0-unit": MassUnit.KG,
            "ranges-0-min_capacity": "0.1",  # Invalid: < 20*0.02 = 0.4 kg
            "ranges-0-max_capacity": "60",
            "ranges-0-d": "0.02",
            "ranges-0-e": "0.02",
            "ranges-0-n": "",
        }
        resp = client.post(reverse("instruments:create"), payload)
        assert resp.status_code == 200
        assert not Instrument.objects.filter(serial_no="MR-ROLLBACK").exists()

    def test_reviewer_can_view_but_cannot_create_or_edit_instruments_or_applicants(self, client, view_env):
        inst = Instrument.objects.create(
            make="Mettler",
            model_name="IND",
            serial_no="IND-1",
            accuracy_class=AccuracyClass.CLASS_III,
            unit=MassUnit.KG,
            max_capacity=Decimal("150"),
            min_capacity=Decimal("1"),
            d=Decimal("0.05"),
            e=Decimal("0.05"),
            n=3000,
        )
        applicant = Applicant.objects.create(name="ClientCo", address="Addr")

        client.force_login(view_env["reviewer"])
        assert client.get(reverse("instruments:list")).status_code == 200
        assert client.get(reverse("instruments:list") + "?q=IND&accuracy_class=III").status_code == 200
        assert client.get(reverse("instruments:detail", args=[inst.pk])).status_code == 200
        assert client.get(reverse("instruments:applicant_list")).status_code == 200

        assert client.get(reverse("instruments:create")).status_code == 403
        assert client.get(reverse("instruments:edit", args=[inst.pk])).status_code == 403
        assert client.get(reverse("instruments:applicant_create")).status_code == 403
        assert client.get(reverse("instruments:applicant_edit", args=[applicant.pk])).status_code == 403


@pytest.mark.django_db
class TestReferenceStandardViews:
    def test_tester_and_reviewer_can_view_only_admin_can_create_and_edit(self, client, view_env):
        today = date.today()
        valid_std = ReferenceStandard.objects.create(
            organization=view_env["org"],
            identifier="SET-VALID",
            description="F1 Box",
            weight_class=ReferenceStandard.WeightClass.F1,
            nominal_range_desc="1 mg - 500 g",
            certificate_no="C-101",
            calibration_date=today - timedelta(days=30),
            expiry_date=today + timedelta(days=335),
        )
        expired_std = ReferenceStandard.objects.create(
            organization=view_env["org"],
            identifier="SET-EXPIRED",
            description="M1 Blocks",
            weight_class=ReferenceStandard.WeightClass.M1,
            nominal_range_desc="20 kg x 10",
            certificate_no="C-102",
            calibration_date=today - timedelta(days=400),
            expiry_date=today - timedelta(days=35),
        )

        # Tester & Reviewer: view OK, create/edit 403
        for user in (view_env["tester"], view_env["reviewer"]):
            client.force_login(user)
            resp_list = client.get(reverse("standards:list"))
            assert resp_list.status_code == 200
            assert "SET-VALID" in resp_list.content.decode()
            assert client.get(reverse("standards:list") + "?status=expired").status_code == 200
            assert client.get(reverse("standards:detail", args=[expired_std.pk])).status_code == 200
            assert client.get(reverse("standards:create")).status_code == 403
            assert client.get(reverse("standards:edit", args=[valid_std.pk])).status_code == 403

        # Admin: create & edit OK; invalid expiry <= calibration rejected
        client.force_login(view_env["admin_user"])
        assert client.get(reverse("standards:create")).status_code == 200

        bad_resp = client.post(
            reverse("standards:create"),
            {
                "organization": view_env["org"].pk,
                "identifier": "SET-BAD",
                "description": "Bad Dates",
                "weight_class": ReferenceStandard.WeightClass.E2,
                "nominal_range_desc": "1 g - 100 g",
                "certificate_no": "C-ERR",
                "calibration_date": "2026-06-10",
                "expiry_date": "2026-06-01",
                "is_active": "on",
            },
        )
        assert bad_resp.status_code == 200
        assert not ReferenceStandard.objects.filter(identifier="SET-BAD").exists()

        ok_resp = client.post(
            reverse("standards:create"),
            {
                "organization": view_env["org"].pk,
                "identifier": "SET-NEW",
                "description": "E2 Precision Set",
                "weight_class": ReferenceStandard.WeightClass.E2,
                "nominal_range_desc": "1 mg - 200 g",
                "certificate_no": "C-NEW-1",
                "calibration_date": "2026-01-15",
                "expiry_date": "2027-01-15",
                "is_active": "on",
            },
        )
        assert ok_resp.status_code == 302
        created = ReferenceStandard.objects.get(identifier="SET-NEW")
        assert client.get(reverse("standards:edit", args=[created.pk])).status_code == 200
