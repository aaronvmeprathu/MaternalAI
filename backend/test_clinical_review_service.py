import io

import fitz
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import AuditLog, ClinicalRecord, ClinicalValue, CorrectionEvent, OCRResult, Patient, Role, User
from app.services.audit_service import record_audit_event
from app.services.clinical_record_service import create_clinical_record
from app.services.clinical_review_service import (
    ClinicalCorrectionConflictError,
    ClinicalCorrectionError,
    ClinicalCorrectionNotFoundError,
    apply_human_correction,
    correct_clinical_value,
)
from app.services.report_service import archive_report, create_report
from app.services.report_storage_service import ReportStorageService


def make_pdf(text: str = "Age: 28 years\nPulse: 80 bpm") -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    output = io.BytesIO()
    document.save(output)
    document.close()
    return output.getvalue()


@pytest.fixture
def review_context(tmp_path):
    engine = create_engine(
        "sqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    storage = ReportStorageService(tmp_path / "private-reports")
    with Session(engine, expire_on_commit=False) as session:
        roles = {name: Role(name=name) for name in ("administrator", "clinician", "reviewer")}
        users = {
            "admin": User(email="review-admin@example.test", password_hash="synthetic", roles=[roles["administrator"]]),
            "owner": User(email="review-owner@example.test", password_hash="synthetic", roles=[roles["clinician"]]),
            "other": User(email="review-other@example.test", password_hash="synthetic", roles=[roles["clinician"]]),
            "reviewer": User(email="review-reviewer@example.test", password_hash="synthetic", roles=[roles["reviewer"]]),
        }
        session.add_all([*roles.values(), *users.values()])
        session.flush()
        patients = {
            "owner": Patient(owner_user_id=users["owner"].id, patient_reference="REVIEW-OWNER"),
            "other": Patient(owner_user_id=users["other"].id, patient_reference="REVIEW-OTHER"),
        }
        session.add_all(patients.values())
        session.commit()
        yield session, storage, users, patients
    engine.dispose()


def make_record(context, *, user_key="owner", text="Age: 28 years\nPulse: 80 bpm"):
    session, storage, users, patients = context
    report = create_report(
        session,
        user=users[user_key],
        patient_id=patients[user_key].id,
        filename="synthetic.pdf",
        source=make_pdf(text),
        storage=storage,
    )
    session.commit()
    ocr = OCRResult(
        report_id=report.id,
        attempt_number=1,
        status="completed",
        extracted_text=text,
        character_count=len(text),
        page_count=1,
    )
    session.add(ocr)
    session.commit()
    record = create_clinical_record(session, user=users[user_key], report_id=report.id, ocr_result_id=ocr.id)
    session.commit()
    return report, ocr, record


def get_value(session, record, field_key="age"):
    return session.scalar(
        select(ClinicalValue).where(
            ClinicalValue.clinical_record_id == record.id,
            ClinicalValue.field_key == field_key,
        )
    )


def test_successful_correction_recalculates_canonical_and_records_audit(review_context):
    context = review_context
    session, _, users, _ = context
    report, _, record = make_record(context)
    value = get_value(session, record)
    original = (value.original_value, value.original_unit, value.source_text, value.extraction_confidence)

    corrected = correct_clinical_value(
        session,
        clinical_record_id=record.id,
        field_key="age",
        user=users["owner"],
        corrected_value="30",
        corrected_unit="years",
        reason="Human review corrected the OCR value.",
    )
    assert corrected.reviewed_value == "30"
    assert corrected.reviewed_unit == "years"
    assert corrected.canonical_numeric_value == 30
    assert corrected.canonical_unit == "years"
    assert (corrected.original_value, corrected.original_unit, corrected.source_text, corrected.extraction_confidence) == original

    event = session.scalar(select(CorrectionEvent).where(CorrectionEvent.clinical_value_id == value.id))
    audit = session.scalar(select(AuditLog).where(AuditLog.action == "clinical_value.correct"))
    assert event is not None
    assert event.previous_value is None
    assert event.new_value == "30"
    assert audit is not None
    assert audit.metadata_json == {
        "clinical_record_id": record.id,
        "clinical_value_id": value.id,
        "report_id": report.id,
        "status": "draft",
    }
    assert set(audit.metadata_json) == {"clinical_record_id", "clinical_value_id", "report_id", "status"}


def test_correction_history_preserves_first_and_second_events(review_context):
    context = review_context
    session, _, users, _ = context
    _, _, record = make_record(context)
    for corrected_value in ("30", "31"):
        correct_clinical_value(
            session,
            clinical_record_id=record.id,
            field_key="age",
            user=users["owner"],
            corrected_value=corrected_value,
            corrected_unit="years",
            reason="Reviewed demographic value.",
        )
    events = session.scalars(
        select(CorrectionEvent).order_by(CorrectionEvent.created_at.asc(), CorrectionEvent.id.asc())
    ).all()
    assert len(events) == 2
    assert {(event.previous_value, event.new_value) for event in events} == {(None, "30"), ("30", "31")}


def test_reason_and_value_validation(review_context):
    context = review_context
    _, _, users, _ = context
    _, _, record = make_record(context)
    with pytest.raises(ClinicalCorrectionError):
        correct_clinical_value(
            context[0], clinical_record_id=record.id, field_key="age", user=users["owner"],
            corrected_value="30", corrected_unit="years", reason=" ",
        )
    with pytest.raises(ClinicalCorrectionError):
        correct_clinical_value(
            context[0], clinical_record_id=record.id, field_key="age", user=users["owner"],
            corrected_value="not numeric", corrected_unit="years", reason="Correction",
        )
    with pytest.raises(ClinicalCorrectionError):
        correct_clinical_value(
            context[0], clinical_record_id=record.id, field_key="age", user=users["owner"],
            corrected_value="30", corrected_unit="stones", reason="Correction",
        )
    with pytest.raises(ClinicalCorrectionError):
        correct_clinical_value(
            context[0], clinical_record_id=record.id, field_key="unknown_field", user=users["owner"],
            corrected_value="30", corrected_unit=None, reason="Correction",
        )


def test_missing_value_is_explicit_and_does_not_invent_canonical_value(review_context):
    context = review_context
    session, _, users, _ = context
    _, _, record = make_record(context)
    value = correct_clinical_value(
        session,
        clinical_record_id=record.id,
        field_key="age",
        user=users["owner"],
        corrected_value=None,
        corrected_unit="years",
        reason="Value could not be verified.",
    )
    assert value.reviewed_value is None
    assert value.canonical_numeric_value is None
    assert value.canonical_unit is None


def test_supported_temperature_and_weight_units_are_converted(review_context):
    context = review_context
    session, _, users, _ = context
    _, _, record = make_record(context, text="Temperature: 37 C\nWeight: 60 kg")
    temperature = correct_clinical_value(
        session, clinical_record_id=record.id, field_key="temperature", user=users["owner"],
        corrected_value="98.6", corrected_unit="F", reason="Unit reviewed",
    )
    weight = correct_clinical_value(
        session, clinical_record_id=record.id, field_key="weight", user=users["owner"],
        corrected_value="150", corrected_unit="lb", reason="Unit reviewed",
    )
    assert temperature.reviewed_value == "98.6"
    assert temperature.reviewed_unit == "F"
    assert temperature.canonical_unit.endswith("C")
    assert temperature.canonical_numeric_value == pytest.approx(37.0, abs=0.01)
    assert weight.reviewed_value == "150"
    assert weight.reviewed_unit == "lb"
    assert weight.canonical_unit == "kg"
    assert weight.canonical_numeric_value == pytest.approx(68.04, abs=0.01)


def test_authorization_and_archived_lifecycle(review_context):
    context = review_context
    session, _, users, _ = context
    report, _, record = make_record(context)
    with pytest.raises(ClinicalCorrectionNotFoundError):
        correct_clinical_value(
            session, clinical_record_id=record.id, field_key="age", user=users["other"],
            corrected_value="30", corrected_unit="years", reason="No access",
        )
    with pytest.raises(Exception):
        correct_clinical_value(
            session, clinical_record_id=record.id, field_key="age", user=users["reviewer"],
            corrected_value="30", corrected_unit="years", reason="No access",
        )
    archive_report(session, user=users["owner"], report_id=report.id)
    session.commit()
    with pytest.raises(ClinicalCorrectionNotFoundError):
        correct_clinical_value(
            session, clinical_record_id=record.id, field_key="age", user=users["owner"],
            corrected_value="30", corrected_unit="years", reason="Archived",
        )


def test_administrator_allowed_and_finalized_record_rejected(review_context):
    context = review_context
    session, _, users, _ = context
    _, _, record = make_record(context)
    value = correct_clinical_value(
        session, clinical_record_id=record.id, field_key="age", user=users["admin"],
        corrected_value="30", corrected_unit="years", reason="Administrator review",
    )
    assert value.reviewed_value == "30"
    record.status = "finalized"
    session.commit()
    with pytest.raises(ClinicalCorrectionConflictError):
        correct_clinical_value(
            session, clinical_record_id=record.id, field_key="age", user=users["admin"],
            corrected_value="31", corrected_unit="years", reason="Should fail",
        )


def test_correction_by_value_id_and_transaction_is_caller_owned(review_context):
    context = review_context
    session, _, users, _ = context
    _, _, record = make_record(context)
    value = get_value(session, record)
    result = correct_clinical_value(
        session, clinical_record_id=record.id, clinical_value_id=value.id, user=users["owner"],
        corrected_value="30", corrected_unit="years", reason="Reviewed by ID",
    )
    assert result.id == value.id
    session.rollback()
    assert session.get(ClinicalValue, value.id).reviewed_value is None
    assert session.scalars(select(CorrectionEvent).where(CorrectionEvent.clinical_value_id == value.id)).all() == []
    assert session.scalars(select(AuditLog).where(AuditLog.action == "clinical_value.correct")).all() == []


def test_persistence_failure_requires_caller_rollback_and_leaves_no_event(review_context, monkeypatch):
    context = review_context
    session, _, users, _ = context
    _, _, record = make_record(context)

    original_flush = session.flush
    calls = {"count": 0}

    def fail_flush(objects=None, *args, **kwargs):
        calls["count"] += 1
        if calls["count"] > 0:
            raise SQLAlchemyError("synthetic persistence failure")
        return original_flush(objects, *args, **kwargs)

    monkeypatch.setattr(session, "flush", fail_flush)
    with pytest.raises(Exception):
        correct_clinical_value(
            session, clinical_record_id=record.id, field_key="age", user=users["owner"],
            corrected_value="30", corrected_unit="years", reason="Persistence test",
        )
    session.rollback()
    monkeypatch.setattr(session, "flush", original_flush)
    assert session.scalars(select(CorrectionEvent)).all() == []
    assert session.scalars(select(AuditLog).where(AuditLog.action == "clinical_value.correct")).all() == []


def test_pure_helper_still_requires_reason_and_preserves_history():
    state = {"reviewed": {"value": "28", "unit": "years"}, "correction_history": []}
    with pytest.raises(ValueError):
        apply_human_correction(state, "30", "years", " ")
    updated = apply_human_correction(state, "30", "years", "Reviewed")
    assert state["reviewed"]["value"] == "28"
    assert updated["correction_history"][0]["previous_value"] == "28"
