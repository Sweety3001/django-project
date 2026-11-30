"""Django model validation, constraint, and OIML integration tests."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.accounts.models import Organization, UserProfile
from apps.core.models import AccuracyClass, AuditLog, Direction, MassUnit, VerdictStatus
from apps.instruments.models import Applicant, Instrument, InstrumentRange
from apps.reports import models as report_models
from apps.standards.models import ReferenceStandard
from apps.tests.models import WeighingLoadRow, WeighingPerformanceTest

User = get_user_model()


@pytest.mark.django_db
class TestInstrumentOIMLValidation:
    def test_valid_instrument_auto_computes_n_and_passes_clean(self):
        inst = Instrument(
            make="Mettler Toledo",
            model_name="ICS425",
            serial_no="SN-001",
            accuracy_class=AccuracyClass.CLASS_III,
            unit=MassUnit.KG,
            max_capacity=Decimal("150.000000"),
            min_capacity=Decimal("1.000000"),
            d=Decimal("0.050000"),
            e=Decimal("0.050000"),
        )
        inst.full_clean()
        assert inst.n == 3000
        inst.save()
        assert "SN-001" in str(inst)

    def test_invalid_oiml_parameters_rejected_by_clean(self):
        # Class III with n = 15000 (> 10000) and Min = 0.5 (< 20*0.05 = 1.0)
        bad_inst = Instrument(
            make="Acme",
            model_name="ScaleX",
            serial_no="SN-BAD-1",
            accuracy_class=AccuracyClass.CLASS_III,
            unit=MassUnit.KG,
            max_capacity=Decimal("750"),
            min_capacity=Decimal("0.5"),
            d=Decimal("0.05"),
            e=Decimal("0.05"),
        )
        with pytest.raises(ValidationError) as exc_info:
            bad_inst.full_clean()
        msg = " ".join(exc_info.value.messages)
        assert "n <= 10000" in msg
        assert "minimum limit" in msg

    def test_mismatched_n_or_aux_device_on_class_iii_rejected(self):
        bad_n = Instrument(
            make="Acme",
            model_name="ScaleY",
            serial_no="SN-BAD-2",
            accuracy_class=AccuracyClass.CLASS_III,
            unit=MassUnit.KG,
            max_capacity=Decimal("150"),
            min_capacity=Decimal("1"),
            d=Decimal("0.05"),
            e=Decimal("0.05"),
            n=2500,  # Wrong: 150 / 0.05 = 3000
        )
        with pytest.raises(ValidationError) as exc_info:
            bad_n.full_clean()
        assert "n" in exc_info.value.message_dict

        bad_aux = Instrument(
            make="Acme",
            model_name="ScaleZ",
            serial_no="SN-BAD-3",
            accuracy_class=AccuracyClass.CLASS_III,
            unit=MassUnit.G,
            max_capacity=Decimal("500"),
            min_capacity=Decimal("10"),
            d=Decimal("0.1"),
            e=Decimal("1"),
            has_auxiliary_device=True,
        )
        with pytest.raises(ValidationError) as exc_info2:
            bad_aux.full_clean()
        assert any("Classes I and II" in m for m in exc_info2.value.messages)

    def test_class_iiii_with_n_below_100_rejected_by_clean(self):
        bad_iiii = Instrument(
            make="Acme",
            model_name="BulkScale",
            serial_no="SN-IIII-60",
            accuracy_class=AccuracyClass.CLASS_IIII,
            unit=MassUnit.G,
            max_capacity=Decimal("300"),
            min_capacity=Decimal("50"),
            d=Decimal("5"),
            e=Decimal("5"),
        )
        with pytest.raises(ValidationError) as exc_info:
            bad_iiii.full_clean()
        msg = " ".join(exc_info.value.messages)
        assert "n >= 100" in msg
        assert "n=60" in msg

    def test_instrument_range_clean_validates_against_parent_class(self):
        inst = Instrument.objects.create(
            make="Sartorius",
            model_name="Cubis",
            serial_no="SN-MR-1",
            accuracy_class=AccuracyClass.CLASS_II,
            range_mode=Instrument.RangeMode.MULTIPLE_RANGE,
            unit=MassUnit.G,
            max_capacity=Decimal("3200"),
            min_capacity=Decimal("5"),
            d=Decimal("0.1"),
            e=Decimal("0.1"),
            n=32000,
        )
        r1 = InstrumentRange(
            instrument=inst,
            range_index=1,
            unit=MassUnit.G,
            min_capacity=Decimal("0.5"),
            max_capacity=Decimal("600"),
            d=Decimal("0.01"),
            e=Decimal("0.01"),
        )
        r1.full_clean()
        assert r1.n == 60000


@pytest.mark.django_db
class TestStandardsReportsAndTestsModels:
    def _create_fixture_data(self):
        org = Organization.objects.create(
            name="National Metrology Lab",
            code="NML-01",
            address="123 Lab Road",
            country="India",
        )
        tester = User.objects.create_user(username="tester1", password="secret")
        reviewer = User.objects.create_user(username="reviewer1", password="secret")
        UserProfile.objects.create(user=tester, organization=org, role=UserProfile.Role.TESTER)
        UserProfile.objects.create(user=reviewer, organization=org, role=UserProfile.Role.REVIEWER)

        applicant = Applicant.objects.create(name="Precision Scales Ltd", address="45 Industrial Park")
        inst = Instrument.objects.create(
            make="Mettler",
            model_name="IND570",
            serial_no="IND-999",
            accuracy_class=AccuracyClass.CLASS_III,
            unit=MassUnit.KG,
            max_capacity=Decimal("150"),
            min_capacity=Decimal("1"),
            d=Decimal("0.05"),
            e=Decimal("0.05"),
            n=3000,
        )
        std = ReferenceStandard.objects.create(
            organization=org,
            identifier="WSET-M1-01",
            description="20 kg cast iron blocks",
            weight_class=ReferenceStandard.WeightClass.M1,
            nominal_range_desc="20 kg x 10",
            certificate_no="CERT-2026-001",
            calibration_date=date(2026, 1, 10),
            expiry_date=date(2027, 1, 10),
        )
        return org, tester, reviewer, applicant, inst, std

    def test_reference_standard_date_validation(self):
        org = Organization.objects.create(name="Lab", code="LAB1", address="Addr", country="IN")
        bad_std = ReferenceStandard(
            organization=org,
            identifier="W1",
            description="Weights",
            weight_class=ReferenceStandard.WeightClass.F1,
            nominal_range_desc="1g-1kg",
            certificate_no="C1",
            calibration_date=date(2026, 6, 1),
            expiry_date=date(2026, 6, 1),
        )
        with pytest.raises(ValidationError):
            bad_std.full_clean()

    def test_report_separation_of_duties_and_test_rows(self):
        org, tester, reviewer, applicant, inst, std = self._create_fixture_data()

        # Reviewer == Tester must fail both clean() and DB CheckConstraint
        same_user_report = report_models.TestReport(
            report_no="R76-2026-0001",
            organization=org,
            applicant=applicant,
            instrument=inst,
            test_start_date=date(2026, 11, 1),
            test_location="Main Lab",
            tester=tester,
            reviewer=tester,
        )
        with pytest.raises(ValidationError) as exc_info:
            same_user_report.full_clean()
        assert "reviewer" in exc_info.value.message_dict

        with pytest.raises(IntegrityError), transaction.atomic():
            same_user_report.save()

        # Valid report with linked standard, weighing rows, verdict, and audit log
        report = report_models.TestReport.objects.create(
            report_no="R76-2026-0002",
            organization=org,
            applicant=applicant,
            instrument=inst,
            test_start_date=date(2026, 11, 1),
            test_end_date=date(2026, 11, 2),
            test_location="Main Lab",
            tester=tester,
            reviewer=reviewer,
        )
        report_models.ReportReferenceStandard.objects.create(
            report=report,
            reference_standard=std,
            certificate_no_snapshot=std.certificate_no,
            expiry_date_snapshot=std.expiry_date,
        )
        assert not std.is_expired_on(date(2026, 11, 1))
        assert std.is_expired_on(date(2027, 1, 10) + timedelta(days=1))

        w_test = WeighingPerformanceTest.objects.create(report=report)
        row = WeighingLoadRow.objects.create(
            test=w_test,
            step_order=1,
            direction=Direction.ASC,
            load_L=Decimal("10.000000"),
            indication_I=Decimal("10.000000"),
        )
        verdict, _ = report_models.TestVerdict.objects.update_or_create(
            report=report,
            test_code=report_models.TestVerdict.TestCode.WEIGHING,
            defaults={"status": VerdictStatus.PASS},
        )
        audit = AuditLog.objects.create(
            report=report,
            actor=tester,
            actor_role="TESTER",
            action="CREATE",
            target_model="TestReport",
            target_id=str(report.pk),
        )

        assert "R76-2026-0002" in str(report)
        assert "R76-2026-0002" in str(row)
        assert "PASS" in str(verdict)
        assert "CREATE" in str(audit)
