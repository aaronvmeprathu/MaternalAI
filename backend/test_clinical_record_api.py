import io

import fitz
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.auth.dependencies import current_user
from app.db.base import Base
from app.db.session import get_request_db_session
from app.models import AuditLog, ClinicalRecord, ClinicalValue, CorrectionEvent, OCRResult, Patient, Role, User
from app.services.report_service import archive_report, create_report
from app.services.report_storage_service import ReportStorageService, get_report_storage_service
from app.services.clinical_record_service import ClinicalRecordPersistenceError, create_clinical_record


def make_pdf(text: str = "Age: 28 years\nPulse: 80 bpm") -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    output = io.BytesIO()
    document.save(output)
    document.close()
    return output.getvalue()


@pytest.fixture
def clinical_record_api(tmp_path):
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
            "admin": User(email="record-api-admin@example.test", password_hash="synthetic", roles=[roles["administrator"]]),
            "owner": User(email="record-api-owner@example.test", password_hash="synthetic", roles=[roles["clinician"]]),
            "other": User(email="record-api-other@example.test", password_hash="synthetic", roles=[roles["clinician"]]),
            "reviewer": User(email="record-api-reviewer@example.test", password_hash="synthetic", roles=[roles["reviewer"]]),
        }
        session.add_all([*roles.values(), *users.values()])
        session.flush()
        patients = {
            "owner": Patient(owner_user_id=users["owner"].id, patient_reference="RECORD-API-OWNER"),
            "other": Patient(owner_user_id=users["other"].id, patient_reference="RECORD-API-OTHER"),
        }
        session.add_all(patients.values())
        session.commit()
        yield session, storage, users, patients
    engine.dispose()


def setup_record(context):
    session, storage, users, patients = context
    report = create_report(
        session,
        user=users["owner"],
        patient_id=patients["owner"].id,
        filename="synthetic.pdf",
        source=make_pdf(),
        storage=storage,
    )
    session.commit()
    ocr = OCRResult(
        report_id=report.id,
        attempt_number=1,
        status="completed",
        extracted_text="Age: 28 years\nPulse: 80 bpm",
        character_count=27,
        page_count=1,
    )
    session.add(ocr)
    session.commit()
    return report, ocr


def client_for(context, user_key):
    session, storage, users, _ = context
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
    app.dependency_overrides[current_user] = lambda: users[user_key]
    return app, TestClient(app)


def clear_overrides(app):
    app.dependency_overrides.pop(get_request_db_session, None)
    app.dependency_overrides.pop(get_report_storage_service, None)
    app.dependency_overrides.pop(current_user, None)


def test_create_list_and_get_clinical_record_api(clinical_record_api):
    context = clinical_record_api
    session, _, _, _ = context
    report, ocr = setup_record(context)
    app, client = client_for(context, "owner")
    try:
        created = client.post(
            f"/api/reports/{report.id}/clinical-records",
            json={"ocr_result_id": ocr.id},
        )
        assert created.status_code == 201, created.text
        payload = created.json()
        assert payload["report_id"] == report.id
        assert payload["source_ocr_result_id"] == ocr.id
        assert payload["version"] == 1
        assert payload["status"] == "draft"
        assert payload["values"]
        assert "storage_key" not in created.text
        assert "extracted_text" not in created.text

        listing = client.get(f"/api/reports/{report.id}/clinical-records")
        assert listing.status_code == 200
        assert [item["version"] for item in listing.json()["records"]] == [1]

        retrieved = client.get(f"/api/clinical-records/{payload['id']}")
        assert retrieved.status_code == 200
        assert retrieved.json()["id"] == payload["id"]
        assert retrieved.json()["values"][0]["verification_status"] in {"unverified", "missing"}
        assert session.get(ClinicalRecord, payload["id"]) is not None
    finally:
        clear_overrides(app)


def test_duplicate_submission_returns_409_and_unknown_request_fields_are_rejected(clinical_record_api):
    context = clinical_record_api
    report, ocr = setup_record(context)
    app, client = client_for(context, "owner")
    try:
        first = client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id})
        assert first.status_code == 201
        duplicate = client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id})
        assert duplicate.status_code == 409
        invalid = client.post(
            f"/api/reports/{report.id}/clinical-records",
            json={"ocr_result_id": ocr.id, "fields": []},
        )
        assert invalid.status_code == 422
    finally:
        clear_overrides(app)


def test_missing_failed_and_mismatched_ocr_are_rejected(clinical_record_api):
    context = clinical_record_api
    session, storage, users, patients = context
    report, _ = setup_record(context)
    failed = OCRResult(
        report_id=report.id,
        attempt_number=2,
        status="failed",
        extracted_text="",
        character_count=0,
        page_count=None,
    )
    other_report = create_report(
        session,
        user=users["other"],
        patient_id=patients["other"].id,
        filename="other.pdf",
        source=make_pdf("Age: 30 years"),
        storage=storage,
    )
    other_ocr = OCRResult(
        report_id=other_report.id,
        attempt_number=1,
        status="completed",
        extracted_text="Age: 30 years",
        character_count=14,
        page_count=1,
    )
    session.add_all([failed, other_ocr])
    session.commit()
    app, client = client_for(context, "owner")
    try:
        assert client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": "missing"}).status_code == 404
        assert client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": failed.id}).status_code == 422
        assert client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": other_ocr.id}).status_code == 404
    finally:
        clear_overrides(app)


def test_archived_report_cannot_create_list_or_retrieve_records(clinical_record_api):
    context = clinical_record_api
    session, _, users, _ = context
    report, ocr = setup_record(context)
    archive_report(session, user=users["owner"], report_id=report.id)
    session.commit()
    app, client = client_for(context, "owner")
    try:
        assert client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id}).status_code == 404
        assert client.get(f"/api/reports/{report.id}/clinical-records").status_code == 404
        assert client.get("/api/clinical-records/missing").status_code == 404
    finally:
        clear_overrides(app)


def test_ownership_admin_and_reviewer_permissions(clinical_record_api):
    context = clinical_record_api
    report, ocr = setup_record(context)
    app, other_client = client_for(context, "other")
    try:
        assert other_client.get(f"/api/reports/{report.id}/clinical-records").status_code == 404
    finally:
        clear_overrides(app)

    app, admin_client = client_for(context, "admin")
    try:
        created = admin_client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id})
        assert created.status_code == 201
        assert admin_client.get(f"/api/reports/{report.id}/clinical-records").status_code == 200
        assert admin_client.get(f"/api/clinical-records/{created.json()['id']}").status_code == 200
    finally:
        clear_overrides(app)

    app, reviewer_client = client_for(context, "reviewer")
    try:
        assert reviewer_client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id}).status_code == 403
        assert reviewer_client.get(f"/api/reports/{report.id}/clinical-records").status_code == 403
    finally:
        clear_overrides(app)


def test_unauthenticated_requests_are_rejected(clinical_record_api):
    context = clinical_record_api
    session, storage, _, _ = context
    report, ocr = setup_record(context)
    from main import app

    def override_session():
        yield session

    app.dependency_overrides[get_request_db_session] = override_session
    app.dependency_overrides[get_report_storage_service] = lambda: storage
    try:
        with TestClient(app) as client:
            assert client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id}).status_code == 401
            assert client.get(f"/api/reports/{report.id}/clinical-records").status_code == 401
            assert client.get("/api/clinical-records/missing").status_code == 401
    finally:
        clear_overrides(app)


def test_audit_metadata_remains_safe(clinical_record_api):
    context = clinical_record_api
    session, _, _, _ = context
    report, ocr = setup_record(context)
    app, client = client_for(context, "owner")
    try:
        response = client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id})
        assert response.status_code == 201
    finally:
        clear_overrides(app)
    audit = session.scalar(select(AuditLog).where(AuditLog.action == "clinical_record.create"))
    assert audit is not None
    assert "Age: 28" not in str(audit.metadata_json)
    assert "storage_key" not in str(audit.metadata_json)
    assert "extracted_text" not in str(audit.metadata_json)


def test_review_endpoint_separates_original_canonical_and_reviewed_values(clinical_record_api):
    context = clinical_record_api
    session, _, _, _ = context
    report, ocr = setup_record(context)
    app, client = client_for(context, "owner")
    try:
        created = client.post(
            f"/api/reports/{report.id}/clinical-records",
            json={"ocr_result_id": ocr.id},
        )
        assert created.status_code == 201, created.text
        record_id = created.json()["id"]
        response = client.get(f"/api/clinical-records/{record_id}/review")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["id"] == record_id
        assert payload["source_ocr_result_id"] == ocr.id
        assert payload["status"] == "draft"
        assert payload["values"]
        value = payload["values"][0]
        assert value["original_value"] is not None
        assert value["source_text"] is not None
        assert value["reviewed_value"] is None
        assert value["reviewed_unit"] is None
        assert value["verification_status"] in {"unverified", "missing"}
        assert "storage_key" not in response.text
        assert "extracted_text" not in response.text
        assert "filesystem" not in response.text.lower()
        persisted = session.get(ClinicalRecord, record_id)
        assert persisted is not None
        assert persisted.status == "draft"
    finally:
        clear_overrides(app)


def test_review_endpoint_supports_empty_records_and_missing_canonical_values(clinical_record_api):
    context = clinical_record_api
    session, _, _, _ = context
    report, _ = setup_record(context)
    empty = ClinicalRecord(report_id=report.id, source_ocr_result_id=None, version=2, status="draft")
    session.add(empty)
    session.flush()
    value = ClinicalValue(
        clinical_record_id=empty.id,
        field_key="unresolved_field",
        label="Unresolved field",
        original_value="not available",
        original_unit=None,
        reviewed_value=None,
        reviewed_unit=None,
        canonical_numeric_value=None,
        canonical_categorical_value=None,
        canonical_unit=None,
        source_text="Unresolved field: not available",
        extraction_confidence="not_found",
        verification_status="missing",
    )
    session.add(value)
    session.commit()
    app, client = client_for(context, "owner")
    try:
        response = client.get(f"/api/clinical-records/{empty.id}/review")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["source_ocr_result_id"] is None
        assert len(payload["values"]) == 1
        reviewed = payload["values"][0]
        assert reviewed["canonical_numeric_value"] is None
        assert reviewed["canonical_categorical_value"] is None
        assert reviewed["canonical_unit"] is None
        assert reviewed["reviewed_value"] is None
        assert reviewed["verification_status"] == "missing"
    finally:
        clear_overrides(app)


def test_review_endpoint_enforces_authorization_and_archived_policy(clinical_record_api):
    context = clinical_record_api
    session, _, users, _ = context
    report, ocr = setup_record(context)
    app, owner_client = client_for(context, "owner")
    try:
        created = owner_client.post(
            f"/api/reports/{report.id}/clinical-records",
            json={"ocr_result_id": ocr.id},
        )
        assert created.status_code == 201
        record_id = created.json()["id"]
    finally:
        clear_overrides(app)

    app, other_client = client_for(context, "other")
    try:
        assert other_client.get(f"/api/clinical-records/{record_id}/review").status_code == 404
    finally:
        clear_overrides(app)

    app, admin_client = client_for(context, "admin")
    try:
        assert admin_client.get(f"/api/clinical-records/{record_id}/review").status_code == 200
    finally:
        clear_overrides(app)

    app, reviewer_client = client_for(context, "reviewer")
    try:
        assert reviewer_client.get(f"/api/clinical-records/{record_id}/review").status_code == 403
    finally:
        clear_overrides(app)

    from app.services.report_service import archive_report
    archive_report(session, user=users["owner"], report_id=report.id)
    session.commit()
    app, archived_client = client_for(context, "owner")
    try:
        assert archived_client.get(f"/api/clinical-records/{record_id}/review").status_code == 404
        assert archived_client.get("/api/clinical-records/missing/review").status_code == 404
    finally:
        clear_overrides(app)


def test_review_endpoint_requires_authentication(clinical_record_api):
    context = clinical_record_api
    session, storage, _, _ = context
    report, ocr = setup_record(context)
    from main import app

    def override_session():
        yield session

    app.dependency_overrides[get_request_db_session] = override_session
    app.dependency_overrides[get_report_storage_service] = lambda: storage
    try:
        with TestClient(app) as client:
            created = client.get("/api/clinical-records/missing/review")
            assert created.status_code == 401
    finally:
        clear_overrides(app)


def test_api_persistence_failure_rolls_back_request_transaction(clinical_record_api, monkeypatch):
    context = clinical_record_api
    session, _, users, _ = context
    report, ocr = setup_record(context)
    from main import app
    import app.api.clinical_records as clinical_record_api_module

    def fail_after_staging(db_session, *, user, report_id, ocr_result_id):
        staged = ClinicalRecord(
            report_id=report_id,
            source_ocr_result_id=ocr_result_id,
            version=1,
            status="draft",
        )
        db_session.add(staged)
        db_session.flush([staged])
        raise ClinicalRecordPersistenceError("The clinical record could not be persisted safely.")

    monkeypatch.setattr(clinical_record_api_module, "create_clinical_record", fail_after_staging)

    def override_session():
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise

    app.dependency_overrides[get_request_db_session] = override_session
    app.dependency_overrides[current_user] = lambda: users["owner"]
    try:
        with TestClient(app) as client:
            response = client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id})
            assert response.status_code == 500
        assert session.scalars(select(ClinicalRecord).where(ClinicalRecord.report_id == report.id)).all() == []
    finally:
        clear_overrides(app)


def test_correction_api_updates_safe_fields_and_preserves_provenance(clinical_record_api):
    context = clinical_record_api
    session, _, _, _ = context
    report, ocr = setup_record(context)
    app, client = client_for(context, "owner")
    try:
        created = client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id})
        assert created.status_code == 201
        record = created.json()
        age = next(item for item in record["values"] if item["field_key"] == "age")
        response = client.patch(
            f"/api/clinical-records/{record['id']}/values/{age['id']}",
            json={"reviewed_value": "30", "reviewed_unit": "years", "reason": "Corrected after human review", "expected_revision": 1},
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["clinical_record_id"] == record["id"]
        assert payload["clinical_value_id"] == age["id"]
        assert payload["reviewed_value"] == "30"
        assert payload["reviewed_unit"] == "years"
        assert payload["canonical_numeric_value"] == 30
        assert payload["canonical_unit"] == "years"
        assert "original_value" not in payload
        assert "source_text" not in payload
        assert "storage_key" not in response.text
        assert "extracted_text" not in response.text
        persisted = session.get(ClinicalValue, age["id"])
        assert persisted.original_value == age["original_value"]
        assert persisted.source_text == age["source_text"]
        assert persisted.extraction_confidence == age["extraction_confidence"]
        assert session.scalar(select(CorrectionEvent).where(CorrectionEvent.id == payload["correction_event_id"])) is not None
    finally:
        clear_overrides(app)


def test_correction_api_history_is_record_and_field_scoped_and_ordered(clinical_record_api):
    context = clinical_record_api
    session, _, _, _ = context
    report, ocr = setup_record(context)
    app, client = client_for(context, "owner")
    try:
        created = client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id})
        assert created.status_code == 201
        record = created.json()
        age = next(item for item in record["values"] if item["field_key"] == "age")
        pulse = next(item for item in record["values"] if item["field_key"] == "pulse")
        for revision, value in enumerate(("30", "31"), start=1):
            response = client.patch(
                f"/api/clinical-records/{record['id']}/values/{age['id']}",
                json={"reviewed_value": value, "reviewed_unit": "years", "reason": "Synthetic correction", "expected_revision": revision},
            )
            assert response.status_code == 200
        record_history = client.get(f"/api/clinical-records/{record['id']}/corrections")
        field_history = client.get(f"/api/clinical-records/{record['id']}/values/{age['id']}/corrections")
        assert record_history.status_code == 200
        assert field_history.status_code == 200
        record_items = record_history.json()["corrections"]
        field_items = field_history.json()["corrections"]
        assert len(record_items) == len(field_items) == 2
        assert all(item["clinical_value_id"] == age["id"] for item in record_items)
        persisted_events = session.scalars(
            select(CorrectionEvent).where(CorrectionEvent.clinical_value_id == age["id"])
        ).all()
        expected_event_ids = [
            event.id for event in sorted(
                persisted_events,
                key=lambda event: (event.created_at, event.id),
            )
        ]
        assert [item["correction_event_id"] for item in field_items] == expected_event_ids
        assert {(item["previous_value"], item["new_value"]) for item in field_items} == {(None, "30"), ("30", "31")}
        empty = client.get(f"/api/clinical-records/{record['id']}/values/{pulse['id']}/corrections")
        assert empty.status_code == 200
        assert empty.json()["corrections"] == []
        missing = client.get(f"/api/clinical-records/{record['id']}/values/missing/corrections")
        assert missing.status_code == 404
    finally:
        clear_overrides(app)


def test_correction_api_validation_and_safe_request_schema(clinical_record_api):
    context = clinical_record_api
    report, ocr = setup_record(context)
    app, client = client_for(context, "owner")
    try:
        created = client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id})
        age = next(item for item in created.json()["values"] if item["field_key"] == "age")
        for body in (
            {"reviewed_value": "30", "reviewed_unit": "stones", "reason": "Invalid unit"},
            {"reviewed_value": "not numeric", "reviewed_unit": "years", "reason": "Invalid value"},
            {"reviewed_value": "30", "reviewed_unit": "years", "reason": "   "},
        ):
            assert client.patch(f"/api/clinical-records/{created.json()['id']}/values/{age['id']}", json=body).status_code == 422
        extra = {"reviewed_value": "30", "reviewed_unit": "years", "reason": "Valid", "original_value": "28"}
        assert client.patch(f"/api/clinical-records/{created.json()['id']}/values/{age['id']}", json=extra).status_code == 422
    finally:
        clear_overrides(app)


def test_correction_api_authorization_lifecycle_and_value_ownership(clinical_record_api):
    context = clinical_record_api
    session, storage, users, patients = context
    report, ocr = setup_record(context)
    other_report = create_report(
        session, user=users["other"], patient_id=patients["other"].id,
        filename="other.pdf", source=make_pdf("Age: 30 years"), storage=storage,
    )
    session.commit()
    other_ocr = OCRResult(
        report_id=other_report.id, attempt_number=1, status="completed",
        extracted_text="Age: 30 years", character_count=14, page_count=1,
    )
    session.add(other_ocr)
    session.commit()
    other_record = create_clinical_record(
        session, user=users["other"], report_id=other_report.id, ocr_result_id=other_ocr.id,
    )
    session.commit()
    app, owner_client = client_for(context, "owner")
    try:
        created = owner_client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id})
        owner_record = created.json()
        owner_value = next(item for item in owner_record["values"] if item["field_key"] == "age")
        other_value = session.scalar(select(ClinicalValue).where(ClinicalValue.clinical_record_id == other_record.id))
    finally:
        clear_overrides(app)

    app, other_client = client_for(context, "other")
    try:
        assert other_client.patch(
            f"/api/clinical-records/{owner_record['id']}/values/{owner_value['id']}",
            json={"reviewed_value": "30", "reviewed_unit": "years", "reason": "Denied", "expected_revision": 1},
        ).status_code == 404
    finally:
        clear_overrides(app)
    app, reviewer_client = client_for(context, "reviewer")
    try:
        assert reviewer_client.patch(
            f"/api/clinical-records/{owner_record['id']}/values/{owner_value['id']}",
            json={"reviewed_value": "30", "reviewed_unit": "years", "reason": "Denied", "expected_revision": 1},
        ).status_code == 403
    finally:
        clear_overrides(app)
    app, admin_client = client_for(context, "admin")
    try:
        assert admin_client.patch(
            f"/api/clinical-records/{owner_record['id']}/values/{owner_value['id']}",
            json={"reviewed_value": "30", "reviewed_unit": "years", "reason": "Admin correction", "expected_revision": 1},
        ).status_code == 200
        assert admin_client.patch(
            f"/api/clinical-records/{owner_record['id']}/values/{other_value.id}",
            json={"reviewed_value": "31", "reviewed_unit": "years", "reason": "Wrong record", "expected_revision": 2},
        ).status_code == 404
    finally:
        clear_overrides(app)

    app, owner_client = client_for(context, "owner")
    try:
        owner_record_obj = session.get(ClinicalRecord, owner_record["id"])
        owner_record_obj.status = "finalized"
        session.commit()
        assert owner_client.patch(
            f"/api/clinical-records/{owner_record['id']}/values/{owner_value['id']}",
            json={"reviewed_value": "32", "reviewed_unit": "years", "reason": "Finalized", "expected_revision": 2},
        ).status_code == 409
        archive_report(session, user=users["owner"], report_id=report.id)
        session.commit()
        assert owner_client.get(f"/api/clinical-records/{owner_record['id']}/corrections").status_code == 404
    finally:
        clear_overrides(app)
