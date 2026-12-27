"""Focused synthetic lifecycle tests; request transactions remain caller-owned."""

import pytest
from sqlalchemy import select

from app.models import AuditLog, ClinicalRecord, ClinicalRecordLifecycleEvent, ClinicalValueVerificationEvent
from app.services.clinical_lifecycle_service import (
    LifecycleConflict, LifecycleError, LifecycleForbidden, LifecycleNotFound,
    complete_review, finalize_record, start_review, verify_value,
)
from app.services.clinical_review_service import ClinicalCorrectionConflictError, correct_clinical_value
from app.services.report_service import archive_report
from test_clinical_review_service import review_context, make_record, get_value  # noqa: F401


def test_full_lifecycle_and_history(review_context):
    session, _, users, _ = review_context
    _, _, record = make_record(review_context)
    values = list(record.values)
    assert record.revision == 1
    start_review(session, record_id=record.id, user=users["owner"], expected_revision=1)
    assert record.status == "in_review" and record.revision == 2
    for value in values:
        disposition = "verified_original" if value.original_value is not None and (
            value.canonical_numeric_value is not None or value.canonical_categorical_value is not None
        ) else "verified_missing"
        verify_value(session, record_id=record.id, value_id=value.id, user=users["owner"],
                     expected_revision=record.revision, disposition=disposition)
        assert value.verified_at is not None
    complete_review(session, record_id=record.id, user=users["owner"], expected_revision=record.revision)
    assert record.reviewed_by_user_id == users["owner"].id
    with pytest.raises(LifecycleError):
        finalize_record(session, record_id=record.id, user=users["owner"], expected_revision=record.revision, confirmed=False)
    finalize_record(session, record_id=record.id, user=users["owner"], expected_revision=record.revision, confirmed=True)
    assert record.status == "finalized" and record.finalized_by_user_id == users["owner"].id
    assert session.scalars(select(ClinicalRecordLifecycleEvent).where(
        ClinicalRecordLifecycleEvent.clinical_record_id == record.id)).all()
    audits = session.scalars(select(AuditLog).where(
        AuditLog.entity_id == record.id,
        AuditLog.action.in_({"clinical_record.start_review", "clinical_record.complete_review", "clinical_record.finalize"}),
    )).all()
    assert audits and all(set(a.metadata_json) <= {"clinical_record_id", "clinical_value_id", "report_id", "status", "revision"} for a in audits)
    with pytest.raises(LifecycleConflict):
        start_review(session, record_id=record.id, user=users["owner"], expected_revision=record.revision)
    with pytest.raises(ClinicalCorrectionConflictError):
        correct_clinical_value(session, clinical_record_id=record.id, field_key="age", user=users["owner"],
                               corrected_value="30", corrected_unit="years", reason="synthetic")


def test_correction_invalidates_verification_and_reopens(review_context):
    session, _, users, _ = review_context
    _, _, record = make_record(review_context)
    age = get_value(session, record)
    original = (age.original_value, age.original_unit, age.source_text, age.extraction_confidence)
    start_review(session, record_id=record.id, user=users["owner"], expected_revision=1)
    verify_value(session, record_id=record.id, value_id=age.id, user=users["owner"],
                 expected_revision=2, disposition="verified_original")
    correct_clinical_value(session, clinical_record_id=record.id, clinical_value_id=age.id,
                           user=users["admin"], corrected_value="30", corrected_unit="years",
                           reason="synthetic correction", expected_revision=3)
    assert age.verification_status == "corrected" and age.verified_by_user_id is None
    assert age.verified_at is None and record.revision == 4
    assert (age.original_value, age.original_unit, age.source_text, age.extraction_confidence) == original
    events = session.scalars(select(ClinicalValueVerificationEvent).where(
        ClinicalValueVerificationEvent.clinical_value_id == age.id).order_by(ClinicalValueVerificationEvent.created_at)).all()
    assert [e.new_status for e in events] == ["verified_original", "corrected"]
    with pytest.raises(LifecycleConflict):
        complete_review(session, record_id=record.id, user=users["owner"], expected_revision=4)
    verify_value(session, record_id=record.id, value_id=age.id, user=users["owner"],
                 expected_revision=4, disposition="verified_corrected")
    assert age.verification_status == "verified_corrected"


def test_reviewed_correction_reopens_and_stale_revision(review_context):
    session, _, users, _ = review_context
    _, _, record = make_record(review_context, text="Age: 28 years")
    for value in record.values:
        if value.original_value is None or value.canonical_numeric_value is None:
            value.verification_status = "verified_missing"
        else:
            value.verification_status = "verified_original"
    record.status = "reviewed"
    record.reviewed_by_user_id = users["owner"].id
    from datetime import datetime, timezone
    record.reviewed_at = datetime.now(timezone.utc)
    session.commit()
    with pytest.raises(LifecycleConflict):
        finalize_record(session, record_id=record.id, user=users["owner"], expected_revision=99, confirmed=True)
    correct_clinical_value(session, clinical_record_id=record.id, field_key="age", user=users["owner"],
                           corrected_value="29", corrected_unit="years", reason="synthetic")
    assert record.status == "in_review" and record.reviewed_by_user_id is None
    assert record.reviewed_at is None and record.revision == 2
    assert session.scalar(select(ClinicalRecordLifecycleEvent).where(
        ClinicalRecordLifecycleEvent.clinical_record_id == record.id,
        ClinicalRecordLifecycleEvent.action == "correction_reopen")) is not None


def test_authorization_and_caller_rollback(review_context):
    session, _, users, _ = review_context
    report, _, record = make_record(review_context)
    with pytest.raises(LifecycleForbidden):
        start_review(session, record_id=record.id, user=users["admin"], expected_revision=1)
    from app.services.report_service import ReportAuthorizationError
    with pytest.raises(ReportAuthorizationError):
        start_review(session, record_id=record.id, user=users["reviewer"], expected_revision=1)
    with pytest.raises(LifecycleNotFound):
        start_review(session, record_id=record.id, user=users["other"], expected_revision=1)
    start_review(session, record_id=record.id, user=users["owner"], expected_revision=1)
    session.rollback()
    session.expire_all()
    reloaded = session.get(ClinicalRecord, record.id)
    assert reloaded.status == "draft" and reloaded.revision == 1
    assert not session.scalars(select(ClinicalRecordLifecycleEvent).where(
        ClinicalRecordLifecycleEvent.clinical_record_id == record.id)).all()
    archive_report(session, user=users["owner"], report_id=report.id)
    session.commit()
    with pytest.raises(LifecycleNotFound):
        start_review(session, record_id=record.id, user=users["owner"], expected_revision=1)


def test_invalid_dispositions_and_missing_acknowledgement(review_context):
    session, _, users, _ = review_context
    _, _, record = make_record(review_context)
    age = get_value(session, record)
    start_review(session, record_id=record.id, user=users["owner"], expected_revision=1)
    with pytest.raises(LifecycleError):
        verify_value(session, record_id=record.id, value_id=age.id, user=users["owner"],
                     expected_revision=2, disposition="verified_corrected")
    with pytest.raises(LifecycleError):
        verify_value(session, record_id=record.id, value_id=age.id, user=users["owner"],
                     expected_revision=2, disposition="verified_missing")
    missing = next((value for value in record.values if value.original_value is None), None)
    assert missing is not None
    verify_value(session, record_id=record.id, value_id=missing.id, user=users["owner"],
                 expected_revision=2, disposition="verified_missing")
    assert missing.reviewed_value is None and missing.canonical_numeric_value is None
