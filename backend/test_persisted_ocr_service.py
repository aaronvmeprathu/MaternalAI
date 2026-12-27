import io

import fitz
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.auth.service import set_user_roles
from app.auth.dependencies import current_user
from app.db.base import Base
from app.db.session import get_request_db_session
from app.models import AuditLog, ClinicalRecord, MedicalReport, OCRResult, Patient, Role, User
from app.services.ocr_service import OCRValidationError
from app.services.persisted_ocr_service import (
    PersistedOCRPersistenceError,
    PersistedOCRUnavailableError,
    extract_persisted_ocr_fields,
    get_persisted_ocr_text,
    list_persisted_ocr_attempts,
    process_persisted_report,
)
from app.services.report_service import ReportNotFoundError, archive_report, create_report
from app.services.report_storage_service import ReportStorageService, get_report_storage_service


def make_pdf(text: str = "Synthetic OCR report") -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    output = io.BytesIO()
    document.save(output)
    document.close()
    return output.getvalue()


def make_png() -> bytes:
    output = io.BytesIO()
    image = Image.new("RGB", (80, 40), "white")
    image.save(output, format="PNG")
    image.close()
    return output.getvalue()


@pytest.fixture
def persisted_ocr_context(tmp_path):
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
            "admin": User(email="ocr-admin@example.test", password_hash="synthetic", roles=[roles["administrator"]]),
            "owner": User(email="ocr-owner@example.test", password_hash="synthetic", roles=[roles["clinician"]]),
            "other": User(email="ocr-other@example.test", password_hash="synthetic", roles=[roles["clinician"]]),
            "reviewer": User(email="ocr-reviewer@example.test", password_hash="synthetic", roles=[roles["reviewer"]]),
        }
        session.add_all([*roles.values(), *users.values()])
        session.flush()
        patients = {
            "owner": Patient(owner_user_id=users["owner"].id, patient_reference="OCR-OWNER"),
            "other": Patient(owner_user_id=users["other"].id, patient_reference="OCR-OTHER"),
        }
        session.add_all(patients.values())
        session.commit()
        yield session, storage, users, patients
    engine.dispose()


def create_persisted_report(session, storage, user, patient, content=None, filename="synthetic.pdf"):
    report = create_report(
        session,
        user=user,
        patient_id=patient.id,
        filename=filename,
        source=content or make_pdf(),
        storage=storage,
    )
    session.commit()
    return report


def test_persisted_ocr_succeeds_for_pdf_and_image(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    pdf_report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    image_report = create_persisted_report(session, storage, users["owner"], patients["owner"], make_png(), "synthetic.png")

    pdf_outcome = process_persisted_report(session, user=users["owner"], report_id=pdf_report.id, storage=storage)
    image_outcome = process_persisted_report(session, user=users["owner"], report_id=image_report.id, storage=storage)
    session.commit()

    assert pdf_outcome.status == "completed"
    assert image_outcome.status == "completed"
    assert pdf_outcome.character_count >= 0
    assert image_outcome.page_count == 1
    assert session.scalar(select(OCRResult).where(OCRResult.id == pdf_outcome.ocr_result_id)).report_id == pdf_report.id


def test_attempts_are_sequential_and_previous_results_are_preserved(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])

    first = process_persisted_report(session, user=users["owner"], report_id=report.id, storage=storage)
    session.commit()
    second = process_persisted_report(session, user=users["owner"], report_id=report.id, storage=storage)
    session.commit()

    results = session.scalars(select(OCRResult).where(OCRResult.report_id == report.id).order_by(OCRResult.attempt_number)).all()
    assert [item.attempt_number for item in results] == [1, 2]
    assert first.ocr_result_id != second.ocr_result_id
    assert results[0].status == "completed"


def test_archived_and_missing_reports_are_rejected_before_storage_access(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    archive_report(session, user=users["owner"], report_id=report.id)
    session.commit()

    class FailingStorage:
        def open_for_read(self, _storage_key):
            raise AssertionError("private storage must not be opened")

    with pytest.raises(ReportNotFoundError):
        process_persisted_report(session, user=users["owner"], report_id=report.id, storage=FailingStorage())
    with pytest.raises(ReportNotFoundError):
        process_persisted_report(session, user=users["owner"], report_id="missing", storage=FailingStorage())


def test_reviewer_and_other_clinician_are_denied_before_storage_access(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])

    class FailingStorage:
        def open_for_read(self, _storage_key):
            raise AssertionError("private storage must not be opened")

    with pytest.raises(ReportNotFoundError):
        process_persisted_report(session, user=users["other"], report_id=report.id, storage=FailingStorage())
    with pytest.raises(Exception) as reviewer_error:
        process_persisted_report(session, user=users["reviewer"], report_id=report.id, storage=FailingStorage())
    assert getattr(reviewer_error.value, "status_code", None) == 403


def test_administrator_can_process_another_clinicians_report(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    outcome = process_persisted_report(session, user=users["admin"], report_id=report.id, storage=storage)
    session.commit()
    assert outcome.status == "completed"


def test_malformed_file_persists_failed_attempt_without_exposing_content(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    storage._safe_path(report.storage_key).write_bytes(b"not a valid PDF")

    outcome = process_persisted_report(session, user=users["owner"], report_id=report.id, storage=storage)
    session.commit()
    result = session.get(OCRResult, outcome.ocr_result_id)
    audit = session.scalar(select(AuditLog).where(AuditLog.entity_id == outcome.ocr_result_id))
    assert outcome.status == "failed"
    assert result.extracted_text == ""
    assert audit is not None
    assert "storage_key" not in str(audit.metadata_json)
    assert "OCR report" not in str(audit.metadata_json)


def test_missing_private_file_persists_failed_attempt(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    storage.delete(report.storage_key)

    outcome = process_persisted_report(session, user=users["owner"], report_id=report.id, storage=storage)
    session.commit()
    assert outcome.status == "failed"


def test_persistence_failure_is_safe_and_does_not_commit(persisted_ocr_context, monkeypatch):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    original_flush = session.flush
    calls = {"count": 0}

    def fail_final_flush(objects=None):
        calls["count"] += 1
        if objects is not None and len(list(objects)) >= 2:
            raise SQLAlchemyError("synthetic database failure")
        return original_flush(objects)

    monkeypatch.setattr(session, "flush", fail_final_flush)
    with pytest.raises(PersistedOCRPersistenceError):
        process_persisted_report(session, user=users["owner"], report_id=report.id, storage=storage)
    session.rollback()
    assert session.scalar(select(OCRResult).where(OCRResult.report_id == report.id)) is None


def test_api_requires_auth_and_returns_safe_metadata(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    from main import app

    def override_session():
        yield session

    app.dependency_overrides[get_request_db_session] = override_session
    app.dependency_overrides[get_report_storage_service] = lambda: storage
    try:
        with TestClient(app) as client:
            unauthenticated = client.post(f"/api/reports/{report.id}/ocr")
            assert unauthenticated.status_code == 401
    finally:
        app.dependency_overrides.pop(get_request_db_session, None)
        app.dependency_overrides.pop(get_report_storage_service, None)


def test_api_persists_authenticated_ocr_and_denies_reviewer(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    from main import app

    def override_session():
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise

    app.dependency_overrides[get_request_db_session] = override_session
    app.dependency_overrides[get_report_storage_service] = lambda: storage
    app.dependency_overrides[current_user] = lambda: users["owner"]
    try:
        with TestClient(app) as client:
            response = client.post(f"/api/reports/{report.id}/ocr")
            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload["status"] == "completed"
            assert "extracted_text" not in payload
            assert "storage_key" not in payload

            app.dependency_overrides[current_user] = lambda: users["reviewer"]
            denied = client.post(f"/api/reports/{report.id}/ocr")
            assert denied.status_code == 403
    finally:
        app.dependency_overrides.pop(get_request_db_session, None)
        app.dependency_overrides.pop(get_report_storage_service, None)
        app.dependency_overrides.pop(current_user, None)


def test_ocr_history_is_deterministic_and_excludes_text(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    first = process_persisted_report(session, user=users["owner"], report_id=report.id, storage=storage)
    session.commit()
    second = process_persisted_report(session, user=users["owner"], report_id=report.id, storage=storage)
    session.commit()

    attempts = list_persisted_ocr_attempts(session, user=users["owner"], report_id=report.id)
    assert [attempt.attempt_number for attempt in attempts] == [1, 2]
    assert [attempt.id for attempt in attempts] == [first.ocr_result_id, second.ocr_result_id]
    assert all(not hasattr(attempt, "storage_key") for attempt in attempts)


def test_completed_ocr_text_is_retrievable_only_for_the_selected_report_attempt(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    other_report = create_persisted_report(session, storage, users["owner"], patients["owner"], make_png(), "other.png")
    outcome = process_persisted_report(session, user=users["owner"], report_id=report.id, storage=storage)
    session.commit()

    result = get_persisted_ocr_text(
        session,
        user=users["owner"],
        report_id=report.id,
        ocr_result_id=outcome.ocr_result_id,
    )
    assert result.report_id == report.id
    assert result.extracted_text
    with pytest.raises(ReportNotFoundError):
        get_persisted_ocr_text(
            session,
            user=users["owner"],
            report_id=other_report.id,
            ocr_result_id=outcome.ocr_result_id,
        )


def test_failed_attempt_text_is_rejected(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    storage.delete(report.storage_key)
    outcome = process_persisted_report(session, user=users["owner"], report_id=report.id, storage=storage)
    session.commit()

    with pytest.raises(PersistedOCRUnavailableError):
        get_persisted_ocr_text(
            session,
            user=users["owner"],
            report_id=report.id,
            ocr_result_id=outcome.ocr_result_id,
        )


def test_ocr_history_access_follows_owner_admin_reviewer_and_archive_policy(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    process_persisted_report(session, user=users["owner"], report_id=report.id, storage=storage)
    session.commit()

    assert len(list_persisted_ocr_attempts(session, user=users["admin"], report_id=report.id)) == 1
    with pytest.raises(ReportNotFoundError):
        list_persisted_ocr_attempts(session, user=users["other"], report_id=report.id)
    with pytest.raises(Exception) as reviewer_error:
        list_persisted_ocr_attempts(session, user=users["reviewer"], report_id=report.id)
    assert getattr(reviewer_error.value, "status_code", None) == 403

    archive_report(session, user=users["owner"], report_id=report.id)
    session.commit()
    with pytest.raises(ReportNotFoundError):
        list_persisted_ocr_attempts(session, user=users["owner"], report_id=report.id)


def test_extraction_preserves_source_attempt_and_does_not_persist_clinical_records(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    result = OCRResult(
        report_id=report.id,
        attempt_number=1,
        engine_name="synthetic",
        status="completed",
        extracted_text="Age: 28 years\nPulse: 80 bpm",
        character_count=27,
        page_count=1,
    )
    session.add(result)
    session.commit()

    extracted = extract_persisted_ocr_fields(
        session,
        user=users["owner"],
        report_id=report.id,
        ocr_result_id=result.id,
    )
    session.commit()
    age = next(field for field in extracted["fields"] if field["key"] == "age")
    assert extracted["report_id"] == report.id
    assert extracted["ocr_result_id"] == result.id
    assert age["value"] == "28"
    assert age["source_text"] == "Age: 28 years"
    assert session.scalar(select(ClinicalRecord).where(ClinicalRecord.report_id == report.id)) is None


def test_empty_and_malformed_ocr_text_are_safe(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    empty = OCRResult(report_id=report.id, attempt_number=1, status="completed", extracted_text="", character_count=0, page_count=1)
    malformed = OCRResult(report_id=report.id, attempt_number=2, status="completed", extracted_text="unstructured text without fields", character_count=32, page_count=1)
    session.add_all([empty, malformed])
    session.commit()

    with pytest.raises(PersistedOCRUnavailableError):
        extract_persisted_ocr_fields(session, user=users["owner"], report_id=report.id, ocr_result_id=empty.id)
    extracted = extract_persisted_ocr_fields(session, user=users["owner"], report_id=report.id, ocr_result_id=malformed.id)
    assert extracted["field_count"] == 0
    assert all(field["value"] is None for field in extracted["fields"])


def test_ocr_read_and_extract_audits_contain_metadata_only(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    result = OCRResult(
        report_id=report.id,
        attempt_number=1,
        engine_name="synthetic",
        status="completed",
        extracted_text="PRIVATE OCR TEXT",
        character_count=16,
        page_count=1,
    )
    session.add(result)
    session.commit()
    get_persisted_ocr_text(session, user=users["owner"], report_id=report.id, ocr_result_id=result.id)
    extract_persisted_ocr_fields(session, user=users["owner"], report_id=report.id, ocr_result_id=result.id)
    session.commit()

    audits = session.scalars(select(AuditLog).where(AuditLog.entity_id == result.id)).all()
    assert {audit.action for audit in audits} >= {"ocr.text.read", "ocr.extract"}
    forbidden = ("PRIVATE OCR TEXT", "storage_key", "storage_dir", "clinical_value")
    assert all(not any(term in str(audit.metadata_json) for term in forbidden) for audit in audits)


def test_api_exposes_history_text_and_transient_extraction_only(persisted_ocr_context):
    session, storage, users, patients = persisted_ocr_context
    report = create_persisted_report(session, storage, users["owner"], patients["owner"])
    result = OCRResult(
        report_id=report.id,
        attempt_number=1,
        engine_name="synthetic",
        status="completed",
        extracted_text="Age: 28 years",
        character_count=14,
        page_count=1,
    )
    session.add(result)
    session.commit()
    from main import app

    def override_session():
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise

    app.dependency_overrides[get_request_db_session] = override_session
    app.dependency_overrides[get_report_storage_service] = lambda: storage
    app.dependency_overrides[current_user] = lambda: users["owner"]
    try:
        with TestClient(app) as client:
            history = client.get(f"/api/reports/{report.id}/ocr")
            assert history.status_code == 200, history.text
            assert history.json()["attempts"][0]["ocr_result_id"] == result.id
            assert "extracted_text" not in history.text
            assert "storage_key" not in history.text

            text_response = client.get(f"/api/reports/{report.id}/ocr/{result.id}")
            assert text_response.status_code == 200, text_response.text
            assert text_response.json()["extracted_text"] == "Age: 28 years"

            extracted = client.post(f"/api/reports/{report.id}/ocr/{result.id}/extract")
            assert extracted.status_code == 200, extracted.text
            assert extracted.json()["ocr_result_id"] == result.id
            assert any(field["key"] == "age" and field["value"] == "28" for field in extracted.json()["fields"])
    finally:
        app.dependency_overrides.pop(get_request_db_session, None)
        app.dependency_overrides.pop(get_report_storage_service, None)
        app.dependency_overrides.pop(current_user, None)

