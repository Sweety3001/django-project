"""Signal guards preventing modifications or deletions on approved/archived reports."""

from __future__ import annotations

from django.db.models.signals import post_save, pre_delete, pre_save
from django.dispatch import receiver

from apps.reports.models import ApprovedReportImmutableError, TestReport, ensure_report_verdicts

_LOCKED_STATUSES = (
    TestReport.WorkflowStatus.APPROVED,
    TestReport.WorkflowStatus.ARCHIVED,
)


def _parent_report_status(instance) -> str | None:
    if isinstance(instance, TestReport):
        if not instance.pk:
            return None
        return TestReport.objects.filter(pk=instance.pk).values_list("status", flat=True).first()
    if hasattr(instance, "report_id") and instance.report_id:
        return TestReport.objects.filter(pk=instance.report_id).values_list("status", flat=True).first()
    if hasattr(instance, "test_id") and instance.test_id:
        test_model = instance._meta.get_field("test").related_model
        return test_model.objects.filter(pk=instance.test_id).values_list("report__status", flat=True).first()
    return None


@receiver(pre_save)
def block_save_on_locked_report(sender, instance, raw=False, **kwargs) -> None:
    if raw or sender._meta.app_label not in ("reports", "r76_tests"):
        return
    if sender._meta.model_name.startswith("historical"):
        return
    status = _parent_report_status(instance)
    if status in _LOCKED_STATUSES:
        raise ApprovedReportImmutableError(
            "Approved or archived reports and their test data cannot be modified."
        )


@receiver(pre_delete)
def block_delete_on_locked_report(sender, instance, **kwargs) -> None:
    if sender._meta.app_label not in ("reports", "r76_tests"):
        return
    if sender._meta.model_name.startswith("historical"):
        return
    status = _parent_report_status(instance)
    if status in _LOCKED_STATUSES:
        raise ApprovedReportImmutableError(
            "Approved or archived reports and their test data cannot be deleted."
        )


@receiver(post_save, sender=TestReport)
def seed_mandatory_verdicts_on_create(
    sender, instance: TestReport, created: bool, raw: bool = False, **kwargs
) -> None:
    """Create mandatory TestVerdict rows (INCOMPLETE or NA) whenever a TestReport is created."""
    if raw or not created or not instance.instrument_id:
        return
    ensure_report_verdicts(instance)
