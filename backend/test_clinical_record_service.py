import io

import fitz
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import AuditLog, ClinicalRecord, ClinicalValue, MedicalReport, OCRResult, Patient, Role, User
from app.services.clinical_record_service import (
    ClinicalRecordConflictError,
    ClinicalRecordError,
    ClinicalRecordPersistenceError,
    create_clinical_record,
)
from app.services.report_service import ReportNotFoundError, archive_report, create_report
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
def clinical_context(tmp_path):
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
            "admin": User(email="record-admin@example.test", password_hash="synthetic", roles=[roles["administrator"]]),
            "owner": User(email="record-owner@example.test", password_hash="synthetic", roles=[roles["clinician"]]),
            "other": User(email="record-other@example.test", password_hash="synthetic", roles=[roles["clinician"]]),
            "reviewer": User(email="record-reviewer@example.test", password_hash="synthetic", roles=[roles["reviewer"]]),
        }
        session.add_all([*roles.values(), *users.values()])
        session.flush()
        patients = {
            "owner": Patient(owner_user_id=users["owner"].id, patient_reference="RECORD-OWNER"),
            "other": Patient(owner_user_id=users["other"].id, patient_reference="RECORD-OTHER"),
        }
        session.add_all(patients.values())
        session.commit()
        yield session, storage, users, patients
    engine.dispose()


def persisted_report(context, *, user_key="owner", patient_key="owner", text=None):
    session, storage, users, patients = context
    report = create_report(
        session,
        user=users[user_key],
        patient_id=patients[patient_key].id,
        filename="synthetic.pdf",
        source=make_pdf(text or "Age: 28 years\nPulse: 80 bpm"),
        storage=storage,
    )
    session.commit()
    return report


def completed_ocr(context, report, *, attempt=1, text="Age: 28 years\nPulse: 80 bpm", status="completed"):
    session = context[0]
    result = OCRResult(
        report_id=report.id,
        attempt_number=attempt,
        status=status,
        extracted_text=text,
        character_count=len(text),
        page_count=1,
    )
    session.add(result)
    session.commit()
    return result


def test_creates_versioned_record_and_preserves_provenance(clinical_context):
    session, storage, users, patients = clinical_context
    report = persisted_report(clinical_context)
    ocr = completed_ocr(clinical_context, report)

    record = create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=ocr.id)
    session.commit()
    values = session.scalars(select(ClinicalValue).where(ClinicalValue.clinical_record_id == record.id)).all()
    age = next(value for value in values if value.field_key == "age")

    assert record.report_id == report.id
    assert record.source_ocr_result_id == ocr.id
    assert record.version == 1
    assert record.status == "draft"
    assert age.original_value == "28"
    assert age.original_unit == "years"
    assert age.source_text == "Age: 28 years"
    assert age.extraction_confidence == "rule_match"
    assert age.canonical_numeric_value == 28
    assert age.canonical_unit == "years"
    assert age.reviewed_value is None
    assert age.reviewed_unit is None
    assert age.verification_status == "unverified"


def test_missing_values_are_preserved_without_fabrication(clinical_context):
    session, _, users, _ = clinical_context
    report = persisted_report(clinical_context, text="Age: 28 years")
    ocr = completed_ocr(clinical_context, report, text="Age: 28 years")

    record = create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=ocr.id)
    session.commit()
    pulse = session.scalar(select(ClinicalValue).where(ClinicalValue.clinical_record_id == record.id, ClinicalValue.field_key == "pulse"))
    assert pulse is not None
    assert pulse.original_value is None
    assert pulse.canonical_numeric_value is None
    assert pulse.reviewed_value is None
    assert pulse.verification_status == "missing"


def test_invalid_values_are_retained_as_unverified_and_not_reviewed(clinical_context):
    session, _, users, _ = clinical_context
    report = persisted_report(clinical_context, text="Age: 2 years\nPulse: not-a-number")
    ocr = completed_ocr(clinical_context, report, text="Age: 2 years\nPulse: not-a-number")

    record = create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=ocr.id)
    session.commit()
    age = session.scalar(select(ClinicalValue).where(ClinicalValue.clinical_record_id == record.id, ClinicalValue.field_key == "age"))
    assert age.original_value == "2"
    assert age.canonical_numeric_value == 2
    assert age.reviewed_value is None
    assert age.verification_status == "unverified"


def test_duplicate_fields_are_rejected_before_persistence(clinical_context, monkeypatch):
    session, _, users, _ = clinical_context
    report = persisted_report(clinical_context)
    ocr = completed_ocr(clinical_context, report)
    monkeypatch.setattr(
        "app.services.clinical_record_service.extract_fields",
        lambda _: {"success": True, "fields": [{"key": "age", "label": "Age", "value": "28"}, {"key": "age", "label": "Age", "value": "29"}], "field_count": 2, "missing_fields": []},
    )

    with pytest.raises(ClinicalRecordError, match="duplicate field keys"):
        create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=ocr.id)
    session.rollback()
    assert session.scalar(select(ClinicalRecord).where(ClinicalRecord.report_id == report.id)) is None


def test_unknown_fields_are_preserved_by_generic_schema(clinical_context, monkeypatch):
    session, _, users, _ = clinical_context
    report = persisted_report(clinical_context)
    ocr = completed_ocr(clinical_context, report)
    unknown = {"key": "custom_marker", "label": "Custom marker", "value": "ABC", "original_value": "ABC", "unit": None, "source_text": "Custom marker: ABC", "confidence": "rule_match", "verification_status": "unverified"}
    monkeypatch.setattr(
        "app.services.clinical_record_service.extract_fields",
        lambda _: {"success": True, "fields": [unknown], "field_count": 1, "missing_fields": []},
    )

    record = create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=ocr.id)
    session.commit()
    value = session.scalar(select(ClinicalValue).where(ClinicalValue.clinical_record_id == record.id))
    assert value.field_key == "custom_marker"
    assert value.original_value == "ABC"


def test_duplicate_same_ocr_is_rejected_and_new_ocr_creates_next_version(clinical_context):
    session, _, users, _ = clinical_context
    report = persisted_report(clinical_context)
    first_ocr = completed_ocr(clinical_context, report, attempt=1)
    second_ocr = completed_ocr(clinical_context, report, attempt=2, text="Age: 29 years")
    first = create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=first_ocr.id)
    session.commit()
    with pytest.raises(ClinicalRecordConflictError):
        create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=first_ocr.id)
    session.rollback()
    second = create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=second_ocr.id)
    session.commit()
    assert first.version == 1
    assert second.version == 2
    assert session.query(ClinicalRecord).count() == 2


def test_archived_failed_or_mismatched_ocr_is_rejected(clinical_context):
    session, _, users, patients = clinical_context
    report = persisted_report(clinical_context)
    other_report = persisted_report(clinical_context, patient_key="other", user_key="other")
    ocr = completed_ocr(clinical_context, report)
    failed = completed_ocr(clinical_context, report, attempt=2, status="failed", text="")
    with pytest.raises(ClinicalRecordError):
        create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=failed.id)
    with pytest.raises(ReportNotFoundError):
        create_clinical_record(session, user=users["owner"], report_id=other_report.id, ocr_result_id=ocr.id)
    archive_report(session, user=users["owner"], report_id=report.id)
    session.commit()
    with pytest.raises(ReportNotFoundError):
        create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=ocr.id)


def test_authorization_allows_owner_and_admin_but_denies_other_clinician_and_reviewer(clinical_context):
    session, _, users, _ = clinical_context
    report = persisted_report(clinical_context)
    ocr = completed_ocr(clinical_context, report)
    with pytest.raises(ReportNotFoundError):
        create_clinical_record(session, user=users["other"], report_id=report.id, ocr_result_id=ocr.id)
    with pytest.raises(Exception) as reviewer_error:
        create_clinical_record(session, user=users["reviewer"], report_id=report.id, ocr_result_id=ocr.id)
    assert getattr(reviewer_error.value, "status_code", None) == 403
    record = create_clinical_record(session, user=users["admin"], report_id=report.id, ocr_result_id=ocr.id)
    session.commit()
    assert record.version == 1


def test_audit_metadata_has_identifiers_only(clinical_context):
    session, _, users, _ = clinical_context
    report = persisted_report(clinical_context)
    ocr = completed_ocr(clinical_context, report, text="PRIVATE OCR TEXT Age: 28 years")
    record = create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=ocr.id)
    session.commit()
    audit = session.scalar(select(AuditLog).where(AuditLog.entity_id == record.id, AuditLog.action == "clinical_record.create"))
    assert audit is not None
    assert audit.actor_user_id == users["owner"].id
    assert set(audit.metadata_json) == {"report_id", "clinical_record_id", "source_ocr_result_id", "version", "status"}
    assert "PRIVATE OCR TEXT" not in str(audit.metadata_json)
    assert "storage_key" not in str(audit.metadata_json)


def test_service_does_not_commit_and_caller_rollback_removes_record_and_values(clinical_context, monkeypatch):
    session, _, users, _ = clinical_context
    report = persisted_report(clinical_context)
    ocr = completed_ocr(clinical_context, report)
    record = create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=ocr.id)
    assert record.id is not None
    assert session.scalar(select(ClinicalRecord).where(ClinicalRecord.id == record.id)) is not None
    session.rollback()
    assert session.scalar(select(ClinicalRecord).where(ClinicalRecord.id == record.id)) is None
    assert session.scalar(select(ClinicalValue).where(ClinicalValue.clinical_record_id == record.id)) is None


def test_database_failure_is_safe_after_caller_rollback(clinical_context, monkeypatch):
    session, _, users, _ = clinical_context
    report = persisted_report(clinical_context)
    ocr = completed_ocr(clinical_context, report)
    original_flush = session.flush

    def fail_value_flush(objects=None):
        if objects is not None and len(list(objects)) > 1:
            raise SQLAlchemyError("synthetic database failure")
        return original_flush(objects)

    monkeypatch.setattr(session, "flush", fail_value_flush)
    with pytest.raises(ClinicalRecordPersistenceError):
        create_clinical_record(session, user=users["owner"], report_id=report.id, ocr_result_id=ocr.id)
    session.rollback()
    assert session.scalar(select(ClinicalRecord).where(ClinicalRecord.report_id == report.id)) is None
    assert session.scalar(select(ClinicalValue).where(ClinicalValue.clinical_record_id == report.id)) is None
