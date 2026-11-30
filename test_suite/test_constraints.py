"""Comprehensive pytest-django tests for all model constraints, validators, and relations."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from apps.accounts.models import Organization, UserProfile
from apps.core.models import AccuracyClass, AuditLog, Direction, MassUnit, VerdictStatus
from apps.instruments.models import Applicant, Instrument, InstrumentRange
from apps.reports import models as report_models
from apps.standards.models import ReferenceStandard
from apps.tests.models import (
    CreepObservationRow,
    CreepTest,
    DiscriminationRow,
    DiscriminationTest,
    EccentricityRow,
    EccentricityTest,
    RepeatabilityRow,
    RepeatabilityTest,
    SensitivityRow,
    SensitivityTest,
    SpanStabilityRunRow,
    SpanStabilityTest,
    TareLoadRow,
    TareTest,
    TemperatureLoadRow,
    TemperatureTest,
    VoltageLoadRow,
    VoltageVariationTest,
    WeighingLoadRow,
    WeighingPerformanceTest,
    ZeroSettingRow,
    ZeroSettingTest,
)

User = get_user_model()


@pytest.fixture
def base_entities(db):
    org = Organization.objects.create(
        name="Central Metrology Lab",
        code="CML-01",
        address="100 Standard Ave",
        country="India",
    )
    tester = User.objects.create_user(username="tester_c", password="pw")
    reviewer = User.objects.create_user(username="reviewer_c", password="pw")
    UserProfile.objects.create(user=tester, organization=org, role=UserProfile.Role.TESTER)
    UserProfile.objects.create(user=reviewer, organization=org, role=UserProfile.Role.REVIEWER)

    applicant = Applicant.objects.create(name="Apex Scales", address="Plot 9")
    inst = Instrument.objects.create(
        make="Mettler",
        model_name="ICS689",
        serial_no="S-1000",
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
        identifier="STD-01",
        description="M1 Weights",
        weight_class=ReferenceStandard.WeightClass.M1,
        nominal_range_desc="1 kg - 20 kg",
        certificate_no="CERT-100",
        calibration_date=date(2026, 1, 1),
        expiry_date=date(2027, 1, 1),
    )
    report = report_models.TestReport.objects.create(
        report_no="R76-2026-CON-01",
        organization=org,
        applicant=applicant,
        instrument=inst,
        test_start_date=date(2026, 11, 1),
        test_location="Bay 1",
        tester=tester,
        reviewer=reviewer,
    )
    return {
        "org": org,
        "tester": tester,
        "reviewer": reviewer,
        "applicant": applicant,
        "inst": inst,
        "std": std,
        "report": report,
    }


@pytest.mark.django_db
class TestAccountsAndStandardsConstraints:
    def test_organization_unique_code_and_protect_on_delete(self, base_entities):
        with pytest.raises(IntegrityError), transaction.atomic():
            Organization.objects.create(name="Dup", code="CML-01", address="Addr", country="IN")

        with pytest.raises(ProtectedError):
            base_entities["org"].delete()

    def test_user_profile_one_to_one_constraint(self, base_entities):
        with pytest.raises(IntegrityError), transaction.atomic():
            UserProfile.objects.create(
                user=base_entities["tester"],
                organization=base_entities["org"],
                role=UserProfile.Role.ADMIN,
            )

    def test_reference_standard_unique_and_db_date_check_constraint(self, base_entities):
        with pytest.raises(IntegrityError), transaction.atomic():
            ReferenceStandard.objects.create(
                organization=base_entities["org"],
                identifier="STD-01",
                description="Duplicate",
                weight_class=ReferenceStandard.WeightClass.F1,
                nominal_range_desc="1 g",
                certificate_no="CERT-2",
                calibration_date=date(2026, 1, 1),
                expiry_date=date(2027, 1, 1),
            )

        with pytest.raises(IntegrityError), transaction.atomic():
            ReferenceStandard.objects.create(
                organization=base_entities["org"],
                identifier="STD-BAD-DATE",
                description="Bad dates",
                weight_class=ReferenceStandard.WeightClass.F1,
                nominal_range_desc="1 g",
                certificate_no="CERT-3",
                calibration_date=date(2026, 5, 10),
                expiry_date=date(2026, 5, 1),
            )


@pytest.mark.django_db
class TestInstrumentConstraints:
    def test_instrument_unique_and_check_constraints(self, base_entities):
        # Unique (make, model_name, serial_no)
        with pytest.raises(IntegrityError), transaction.atomic():
            Instrument.objects.create(
                make="Mettler",
                model_name="ICS689",
                serial_no="S-1000",
                accuracy_class=AccuracyClass.CLASS_III,
                unit=MassUnit.KG,
                max_capacity=Decimal("150"),
                min_capacity=Decimal("1"),
                d=Decimal("0.05"),
                e=Decimal("0.05"),
                n=3000,
            )

        # chk_inst_max_gt_min
        with pytest.raises(IntegrityError), transaction.atomic():
            Instrument.objects.create(
                make="M",
                model_name="A",
                serial_no="S-1",
                accuracy_class=AccuracyClass.CLASS_III,
                unit=MassUnit.KG,
                max_capacity=Decimal("1"),
                min_capacity=Decimal("5"),
                d=Decimal("0.05"),
                e=Decimal("0.05"),
                n=20,
            )

        # chk_inst_e_gte_d
        with pytest.raises(IntegrityError), transaction.atomic():
            Instrument.objects.create(
                make="M",
                model_name="B",
                serial_no="S-2",
                accuracy_class=AccuracyClass.CLASS_III,
                unit=MassUnit.KG,
                max_capacity=Decimal("100"),
                min_capacity=Decimal("1"),
                d=Decimal("0.10"),
                e=Decimal("0.05"),
                n=2000,
            )

        # chk_inst_temp_range
        with pytest.raises(IntegrityError), transaction.atomic():
            Instrument.objects.create(
                make="M",
                model_name="C",
                serial_no="S-3",
                accuracy_class=AccuracyClass.CLASS_III,
                unit=MassUnit.KG,
                max_capacity=Decimal("100"),
                min_capacity=Decimal("1"),
                d=Decimal("0.05"),
                e=Decimal("0.05"),
                n=2000,
                temp_min_c=Decimal("40.00"),
                temp_max_c=Decimal("10.00"),
            )

    def test_instrument_clean_rejects_excessive_subtractive_tare(self):
        inst = Instrument(
            make="M",
            model_name="TareBad",
            serial_no="S-TARE",
            accuracy_class=AccuracyClass.CLASS_III,
            unit=MassUnit.KG,
            max_capacity=Decimal("150"),
            min_capacity=Decimal("1"),
            d=Decimal("0.05"),
            e=Decimal("0.05"),
            max_subtractive_tare=Decimal("160"),
        )
        with pytest.raises(ValidationError) as exc_info:
            inst.full_clean()
        assert "max_subtractive_tare" in exc_info.value.message_dict

    def test_instrument_range_constraints(self, base_entities):
        inst = base_entities["inst"]
        InstrumentRange.objects.create(
            instrument=inst,
            range_index=1,
            unit=MassUnit.KG,
            min_capacity=Decimal("1"),
            max_capacity=Decimal("60"),
            d=Decimal("0.02"),
            e=Decimal("0.02"),
            n=3000,
        )
        # Duplicate range_index
        with pytest.raises(IntegrityError), transaction.atomic():
            InstrumentRange.objects.create(
                instrument=inst,
                range_index=1,
                unit=MassUnit.KG,
                min_capacity=Decimal("1"),
                max_capacity=Decimal("150"),
                d=Decimal("0.05"),
                e=Decimal("0.05"),
                n=3000,
            )
        # e < d
        with pytest.raises(IntegrityError), transaction.atomic():
            InstrumentRange.objects.create(
                instrument=inst,
                range_index=2,
                unit=MassUnit.KG,
                min_capacity=Decimal("1"),
                max_capacity=Decimal("150"),
                d=Decimal("0.1"),
                e=Decimal("0.05"),
                n=3000,
            )


@pytest.mark.django_db
class TestReportAndVerdictConstraints:
    def test_report_unique_no_date_check_and_validators(self, base_entities):
        org = base_entities["org"]
        applicant = base_entities["applicant"]
        inst = base_entities["inst"]
        tester = base_entities["tester"]

        # Duplicate report_no
        with pytest.raises(IntegrityError), transaction.atomic():
            report_models.TestReport.objects.create(
                report_no="R76-2026-CON-01",
                organization=org,
                applicant=applicant,
                instrument=inst,
                test_start_date=date(2026, 11, 1),
                test_location="Bay 1",
                tester=tester,
            )

        # DB CheckConstraint chk_report_dates
        with pytest.raises(IntegrityError), transaction.atomic():
            report_models.TestReport.objects.create(
                report_no="R76-2026-BAD-DATE",
                organization=org,
                applicant=applicant,
                instrument=inst,
                test_start_date=date(2026, 11, 5),
                test_end_date=date(2026, 11, 1),
                test_location="Bay 1",
                tester=tester,
            )

        # Field validators (humidity > 100, pressure < 500)
        bad_env = report_models.TestReport(
            report_no="R76-2026-BAD-ENV",
            organization=org,
            applicant=applicant,
            instrument=inst,
            test_start_date=date(2026, 11, 1),
            test_location="Bay 1",
            tester=tester,
            rel_humidity_start_pct=Decimal("105.00"),
            pressure_hpa=Decimal("400.00"),
        )
        with pytest.raises(ValidationError) as exc_info:
            bad_env.full_clean()
        assert "rel_humidity_start_pct" in exc_info.value.message_dict
        assert "pressure_hpa" in exc_info.value.message_dict

    def test_report_reference_standard_and_verdict_uniqueness_and_protect(self, base_entities):
        report = base_entities["report"]
        std = base_entities["std"]

        report_models.ReportReferenceStandard.objects.create(
            report=report,
            reference_standard=std,
            certificate_no_snapshot=std.certificate_no,
            expiry_date_snapshot=std.expiry_date,
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            report_models.ReportReferenceStandard.objects.create(
                report=report,
                reference_standard=std,
                certificate_no_snapshot=std.certificate_no,
                expiry_date_snapshot=std.expiry_date,
            )

        report_models.TestVerdict.objects.update_or_create(
            report=report,
            test_code=report_models.TestVerdict.TestCode.SENSITIVITY,
            defaults={"status": VerdictStatus.PASS},
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            report_models.TestVerdict.objects.create(
                report=report,
                test_code=report_models.TestVerdict.TestCode.SENSITIVITY,
                status=VerdictStatus.FAIL,
            )

        # PROTECT constraints prevent deleting referenced instrument, applicant, standard, or audited report
        with pytest.raises(ProtectedError):
            base_entities["inst"].delete()
        with pytest.raises(ProtectedError):
            base_entities["applicant"].delete()
        with pytest.raises(ProtectedError):
            std.delete()

        AuditLog.objects.create(
            report=report,
            actor=base_entities["tester"],
            actor_role="TESTER",
            action="SUBMIT",
            target_model="TestReport",
            target_id=str(report.pk),
        )
        with pytest.raises(ProtectedError):
            report.delete()


@pytest.mark.django_db
class TestR76TestSheetConstraints:
    def test_one_to_one_and_row_uniqueness_across_test_sheets(self, base_entities):
        report = base_entities["report"]

        # Weighing: OneToOne + unique (test, direction, step_order)
        w_test = WeighingPerformanceTest.objects.create(report=report)
        with pytest.raises(IntegrityError), transaction.atomic():
            WeighingPerformanceTest.objects.create(report=report)

        WeighingLoadRow.objects.create(
            test=w_test, step_order=1, direction=Direction.ASC, load_L=Decimal("10"), indication_I=Decimal("10")
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            WeighingLoadRow.objects.create(
                test=w_test, step_order=1, direction=Direction.ASC, load_L=Decimal("20"), indication_I=Decimal("20")
            )

        # Eccentricity: unique (test, position_code)
        ecc = EccentricityTest.objects.create(report=report, test_load_L=Decimal("50"))
        EccentricityRow.objects.create(
            test=ecc, position_code="POS_1", position_label="Front Left", load_L=Decimal("50"), indication_I=Decimal("50")
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            EccentricityRow.objects.create(
                test=ecc, position_code="POS_1", position_label="Duplicate", load_L=Decimal("50"), indication_I=Decimal("50")
            )

        # Repeatability: unique (test, series_label, run_number)
        rep = RepeatabilityTest.objects.create(report=report)
        RepeatabilityRow.objects.create(
            test=rep, series_label="50PCT", run_number=1, load_L=Decimal("75"), indication_I=Decimal("75")
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            RepeatabilityRow.objects.create(
                test=rep, series_label="50PCT", run_number=1, load_L=Decimal("75"), indication_I=Decimal("75")
            )

        # Tare: unique (test, tare_value_T, direction, step_order)
        tare = TareTest.objects.create(report=report)
        TareLoadRow.objects.create(
            test=tare, tare_value_T=Decimal("20"), direction=Direction.ASC, step_order=1, load_L=Decimal("10"), indication_I=Decimal("10")
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            TareLoadRow.objects.create(
                test=tare, tare_value_T=Decimal("20"), direction=Direction.ASC, step_order=1, load_L=Decimal("10"), indication_I=Decimal("10")
            )

        # Creep: unique (test, elapsed_minutes) + MaxValueValidator(240)
        creep = CreepTest.objects.create(
            report=report,
            test_load_L=Decimal("150"),
            temp_start_c=Decimal("22.0"),
            temp_end_c=Decimal("22.5"),
            zero_before_P0=Decimal("0"),
            zero_after_P0=Decimal("0"),
        )
        CreepObservationRow.objects.create(test=creep, elapsed_minutes=0, indication_I=Decimal("150"))
        with pytest.raises(IntegrityError), transaction.atomic():
            CreepObservationRow.objects.create(test=creep, elapsed_minutes=0, indication_I=Decimal("150"))

        bad_creep_row = CreepObservationRow(test=creep, elapsed_minutes=300, indication_I=Decimal("150"))
        with pytest.raises(ValidationError):
            bad_creep_row.full_clean()

        # SpanStability: unique (test, run_index) + RH validator
        span = SpanStabilityTest.objects.create(report=report, test_load_L=Decimal("150"))
        now = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)
        SpanStabilityRunRow.objects.create(
            test=span,
            run_index=1,
            measured_at=now,
            ambient_temp_c=Decimal("22.0"),
            rel_humidity_pct=Decimal("50.0"),
            load_L=Decimal("150"),
            indication_I=Decimal("150"),
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            SpanStabilityRunRow.objects.create(
                test=span,
                run_index=1,
                measured_at=now,
                ambient_temp_c=Decimal("22.0"),
                rel_humidity_pct=Decimal("50.0"),
                load_L=Decimal("150"),
                indication_I=Decimal("150"),
            )

    def test_remaining_test_sheet_models_instantiate_and_stringify(self, base_entities):
        report = base_entities["report"]

        z = ZeroSettingTest.objects.create(report=report)
        zr = ZeroSettingRow.objects.create(test=z, indication_I=Decimal("0"))
        disc = DiscriminationTest.objects.create(report=report)
        discr = DiscriminationRow.objects.create(test=disc, base_load_L=Decimal("1"), extra_load_added=Decimal("0.07"))
        sens = SensitivityTest.objects.create(report=report)
        sensr = SensitivityRow.objects.create(
            test=sens,
            base_load_L=Decimal("0"),
            extra_load_mpe=Decimal("0.025"),
            midpoint_before_mm=Decimal("10.0"),
            midpoint_after_mm=Decimal("12.0"),
            min_required_mm=Decimal("1.5"),
        )
        temp = TemperatureTest.objects.create(report=report, chamber_id="CH-01")
        tempr = TemperatureLoadRow.objects.create(
            test=temp, step_index=1, chamber_temp_c=Decimal("20.0"), load_L=Decimal("0"), indication_I=Decimal("0")
        )
        volt = VoltageVariationTest.objects.create(report=report, nominal_voltage_v=Decimal("230.00"))
        voltr = VoltageLoadRow.objects.create(
            test=volt, test_voltage_v=Decimal("195.50"), load_L=Decimal("150"), indication_I=Decimal("150")
        )

        for obj in (z, zr, disc, discr, sens, sensr, temp, tempr, volt, voltr):
            assert report.report_no in str(obj)
