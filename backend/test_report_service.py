import io

import fitz
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import AuditLog, MedicalReport, Patient, Role, User
from app.services.report_service import (
    DuplicateActiveReportError,
    InactivePatientError,
    ReportAuthorizationError,
    ReportNotFoundError,
    ReportPersistenceError,
    archive_report,
    create_report,
    get_report,
    list_reports,
)
from app.services.report_storage_service import ReportStorageService


def make_pdf(text: str = "Synthetic report content") -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    output = io.BytesIO()
    document.save(output)
    document.close()
    return output.getvalue()


@pytest.fixture
def report_context(tmp_path):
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
        session.add_all(roles.values())
        users = {
            "admin": User(email="admin@example.test", password_hash="synthetic", roles=[roles["administrator"]]),
            "owner": User(email="owner@example.test", password_hash="synthetic", roles=[roles["clinician"]]),
            "other": User(email="other@example.test", password_hash="synthetic", roles=[roles["clinician"]]),
            "reviewer": User(email="reviewer@example.test", password_hash="synthetic", roles=[roles["reviewer"]]),
        }
        session.add_all(users.values())
        session.flush()
        patients = {
            "owner": Patient(owner_user_id=users["owner"].id, patient_reference="SYNTH-REPORT-OWNER"),
            "other": Patient(owner_user_id=users["other"].id, patient_reference="SYNTH-REPORT-OTHER"),
            "inactive": Patient(owner_user_id=users["owner"].id, patient_reference="SYNTH-REPORT-INACTIVE", is_active=False),
        }
        session.add_all(patients.values())
        session.commit()
        yield session, storage, users, patients
    engine.dispose()


def stored_files(storage):
    return [path for path in storage.storage_dir.rglob("*") if path.is_file()]


def test_create_report_persists_metadata_and_safe_audit(report_context):
    session, storage, users, patients = report_context
    report = create_report(
        session,
        user=users["owner"],
        patient_id=patients["owner"].id,
        filename="..\\synthetic-report.pdf",
        source=make_pdf("PRIVATE OCR CONTENT MUST NOT BE AUDITED"),
        storage=storage,
    )
    session.commit()

    audit = session.scalar(select(AuditLog).where(AuditLog.entity_id == report.id, AuditLog.action == "report.upload"))
    assert report.status == "uploaded"
    assert report.storage_key not in report.original_filename
    assert audit is not None
    assert "PRIVATE OCR CONTENT" not in str(audit.metadata_json)
    assert set(audit.metadata_json) == {"report_id", "patient_id", "size_bytes", "media_type", "sha256", "status"}
    assert len(stored_files(storage)) == 1


def test_create_report_rejects_missing_inactive_and_unauthorized_patients(report_context):
    session, storage, users, patients = report_context
    with pytest.raises(ReportNotFoundError):
        create_report(session, user=users["owner"], patient_id="missing", filename="report.pdf", source=make_pdf(), storage=storage)
    with pytest.raises(InactivePatientError):
        create_report(session, user=users["owner"], patient_id=patients["inactive"].id, filename="report.pdf", source=make_pdf(), storage=storage)
    with pytest.raises(ReportNotFoundError):
        create_report(session, user=users["owner"], patient_id=patients["other"].id, filename="report.pdf", source=make_pdf(), storage=storage)
    with pytest.raises(ReportAuthorizationError):
        create_report(session, user=users["reviewer"], patient_id=patients["owner"].id, filename="report.pdf", source=make_pdf(), storage=storage)
    assert stored_files(storage) == []


def test_administrator_can_create_for_other_owner(report_context):
    session, storage, users, patients = report_context
    report = create_report(session, user=users["admin"], patient_id=patients["other"].id, filename="admin.pdf", source=make_pdf(), storage=storage)
    session.commit()
    assert report.uploaded_by_user_id == users["admin"].id


def test_duplicate_active_report_is_rejected_and_new_file_is_removed(report_context):
    session, storage, users, patients = report_context
    content = make_pdf()
    create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="one.pdf", source=content, storage=storage)
    session.commit()
    with pytest.raises(DuplicateActiveReportError) as error:
        create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="two.pdf", source=content, storage=storage)
    assert error.value.status_code == 409
    assert len(stored_files(storage)) == 1


def test_database_failure_removes_only_new_file(report_context, monkeypatch):
    session, storage, users, patients = report_context
    original_flush = session.flush

    def fail_flush(*args, **kwargs):
        raise RuntimeError("synthetic database failure")

    monkeypatch.setattr(session, "flush", fail_flush)
    with pytest.raises(ReportPersistenceError):
        create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="failed.pdf", source=make_pdf(), storage=storage)
    assert stored_files(storage) == []
    monkeypatch.setattr(session, "flush", original_flush)


def test_cleanup_failure_returns_actionable_storage_key(report_context, monkeypatch):
    session, storage, users, patients = report_context

    def fail_flush(*args, **kwargs):
        raise RuntimeError("synthetic database failure")

    original_delete = storage.delete
    monkeypatch.setattr(session, "flush", fail_flush)
    monkeypatch.setattr(storage, "delete", lambda _: (_ for _ in ()).throw(OSError("synthetic cleanup failure")))
    with pytest.raises(ReportPersistenceError) as raised:
        create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="orphan.pdf", source=make_pdf(), storage=storage)
    assert raised.value.reconciliation_storage_key
    assert "reconcile storage key" not in raised.value.detail
    assert len(stored_files(storage)) == 1
    monkeypatch.setattr(storage, "delete", original_delete)
    for path in stored_files(storage):
        path.unlink()


def test_cleanup_failure_keeps_reconciliation_key_out_of_public_detail(report_context, monkeypatch):
    session, storage, users, patients = report_context

    def fail_flush(*args, **kwargs):
        raise RuntimeError("synthetic database failure")

    monkeypatch.setattr(session, "flush", fail_flush)
    monkeypatch.setattr(storage, "delete", lambda _: (_ for _ in ()).throw(OSError("synthetic cleanup failure")))
    with pytest.raises(ReportPersistenceError) as raised:
        create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="private-key.pdf", source=make_pdf(), storage=storage)
    error = raised.value
    assert error.reconciliation_storage_key
    assert error.reconciliation_storage_key not in error.detail
    assert "private-key.pdf" not in error.detail
    monkeypatch.setattr(storage, "delete", ReportStorageService.delete.__get__(storage, ReportStorageService))
    storage.delete(error.reconciliation_storage_key)


def test_failed_persistence_does_not_rollback_caller_transaction_or_pending_changes(report_context, monkeypatch):
    session, storage, users, patients = report_context
    patients["owner"].display_name = "caller-pending-change"
    rollback_calls = []
    original_rollback = session.rollback

    def unexpected_rollback():
        rollback_calls.append(True)
        raise AssertionError("report service must not roll back the caller session")

    def fail_flush(*args, **kwargs):
        raise RuntimeError("synthetic database failure")

    monkeypatch.setattr(session, "rollback", unexpected_rollback)
    monkeypatch.setattr(session, "flush", fail_flush)
    with pytest.raises(ReportPersistenceError):
        create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="failed-owner.pdf", source=make_pdf(), storage=storage)
    assert rollback_calls == []
    assert patients["owner"].display_name == "caller-pending-change"
    monkeypatch.setattr(session, "rollback", original_rollback)
    session.rollback()


def test_caller_rollback_removes_report_and_audit_after_successful_service_call(report_context):
    session, storage, users, patients = report_context
    report = create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="caller-rollback.pdf", source=make_pdf(), storage=storage)
    assert session.scalar(select(AuditLog).where(AuditLog.entity_id == report.id)) is not None
    session.rollback()
    assert session.get(MedicalReport, report.id) is None
    assert session.scalar(select(AuditLog).where(AuditLog.entity_id == report.id)) is None
    storage.delete(report.storage_key)


def test_archival_preserves_file_bytes(report_context):
    session, storage, users, patients = report_context
    content = make_pdf("archive bytes must remain unchanged")
    report = create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="archive-bytes.pdf", source=content, storage=storage)
    session.commit()
    with storage.open_for_read(report.storage_key) as stored_file:
        before = stored_file.read()
    archive_report(session, user=users["owner"], report_id=report.id)
    session.commit()
    with storage.open_for_read(report.storage_key) as stored_file:
        after = stored_file.read()
    assert before == content == after


def test_identical_reports_for_different_patients_are_allowed(report_context):
    session, storage, users, patients = report_context
    content = make_pdf("same content, different patient")
    first = create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="owner.pdf", source=content, storage=storage)
    session.commit()
    second = create_report(session, user=users["other"], patient_id=patients["other"].id, filename="other.pdf", source=content, storage=storage)
    session.commit()
    assert first.id != second.id
    assert first.sha256 == second.sha256


def test_archived_duplicate_can_be_uploaded_again(report_context):
    session, storage, users, patients = report_context
    content = make_pdf("archived duplicate can return")
    first = create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="old.pdf", source=content, storage=storage)
    session.commit()
    archive_report(session, user=users["owner"], report_id=first.id)
    session.commit()
    second = create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="new.pdf", source=content, storage=storage)
    session.commit()
    assert second.id != first.id
    assert second.status == "uploaded"


def test_administrator_can_list_retrieve_and_archive_across_owners(report_context):
    session, storage, users, patients = report_context
    owner_report = create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="owner-admin.pdf", source=make_pdf("owner"), storage=storage)
    other_report = create_report(session, user=users["other"], patient_id=patients["other"].id, filename="other-admin.pdf", source=make_pdf("other"), storage=storage)
    session.commit()
    assert [item.id for item in list_reports(session, user=users["admin"], patient_id=patients["owner"].id)] == [owner_report.id]
    assert get_report(session, user=users["admin"], report_id=other_report.id).id == other_report.id
    archived = archive_report(session, user=users["admin"], report_id=other_report.id)
    session.commit()
    assert archived.status == "archived"


def test_reviewer_report_listing_is_denied(report_context):
    session, storage, users, patients = report_context
    create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="reviewer-denied.pdf", source=make_pdf(), storage=storage)
    session.commit()
    with pytest.raises(ReportAuthorizationError):
        list_reports(session, user=users["reviewer"], patient_id=patients["owner"].id)


def test_storage_store_errors_propagate_without_report_record(report_context):
    session, _, users, patients = report_context

    class FailingStorage:
        def store(self, filename, source):
            raise OSError("synthetic storage unavailable")

    with pytest.raises(OSError, match="synthetic storage unavailable"):
        create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="storage-failure.pdf", source=make_pdf(), storage=FailingStorage())
    assert session.scalars(select(MedicalReport)).all() == []


def test_report_access_listing_and_archival_enforce_ownership(report_context):
    session, storage, users, patients = report_context
    report = create_report(session, user=users["owner"], patient_id=patients["owner"].id, filename="owned.pdf", source=make_pdf(), storage=storage)
    session.commit()

    assert get_report(session, user=users["owner"], report_id=report.id).id == report.id
    assert get_report(session, user=users["admin"], report_id=report.id).id == report.id
    with pytest.raises(ReportNotFoundError):
        get_report(session, user=users["other"], report_id=report.id)
    with pytest.raises(ReportAuthorizationError):
        get_report(session, user=users["reviewer"], report_id=report.id)

    assert len(list_reports(session, user=users["owner"], patient_id=patients["owner"].id)) == 1
    archived = archive_report(session, user=users["owner"], report_id=report.id)
    session.commit()
    assert archived.status == "archived"
    assert list_reports(session, user=users["owner"], patient_id=patients["owner"].id) == []
    assert len(list_reports(session, user=users["owner"], patient_id=patients["owner"].id, include_archived=True)) == 1
    audit = session.scalars(select(AuditLog).where(AuditLog.entity_id == report.id).order_by(AuditLog.created_at)).all()
    assert [item.action for item in audit] == ["report.upload", "report.archive"]
    assert all("PRIVATE" not in str(item.metadata_json) for item in audit)
