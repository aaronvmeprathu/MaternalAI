"""Authorization-aware medical report persistence service.

This service deliberately has no HTTP or route dependencies. Callers provide
the authenticated ``User`` and an existing SQLAlchemy session, allowing the
application's current request transaction lifecycle to remain in control.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import BinaryIO, Iterable

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import MedicalReport, Patient, User

from .audit_service import record_audit_event
from .report_storage_service import ReportStorageService, StoredReport, get_report_storage_service


class ReportServiceError(ValueError):
    """Base error with an HTTP-ready status code for a future API adapter."""

    status_code = 400

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class ReportAuthorizationError(ReportServiceError):
    status_code = 403


class ReportNotFoundError(ReportServiceError):
    status_code = 404


class InactivePatientError(ReportServiceError):
    status_code = 409


class DuplicateActiveReportError(ReportServiceError):
    status_code = 409


class ReportPersistenceError(ReportServiceError):
    status_code = 500

    def __init__(self, detail: str, *, reconciliation_storage_key: str | None = None):
        super().__init__(detail)
        # Internal-only reconciliation data. API adapters must use ``detail``
        # for clients and must never serialize this attribute.
        self.reconciliation_storage_key = reconciliation_storage_key


def _role_names(user: User) -> set[str]:
    return {role.name for role in user.roles}


def _is_administrator(user: User) -> bool:
    return "administrator" in _role_names(user)


def _is_clinician_owner(user: User, patient: Patient) -> bool:
    return "clinician" in _role_names(user) and patient.owner_user_id == user.id


def _require_patient_for_creation(session: Session, user: User, patient_id: str) -> Patient:
    roles = _role_names(user)
    if "administrator" not in roles and "clinician" not in roles:
        raise ReportAuthorizationError("Report upload is not permitted for this account.")

    with session.no_autoflush:
        patient = session.scalar(select(Patient).where(Patient.id == patient_id))
    if patient is None:
        raise ReportNotFoundError("Patient not found.")
    if not patient.is_active:
        raise InactivePatientError("Reports cannot be uploaded for an inactive patient.")
    if not _is_administrator(user) and not _is_clinician_owner(user, patient):
        # Do not disclose another clinician's patient to the caller.
        raise ReportNotFoundError("Patient not found.")
    return patient


def _require_report_access(
    session: Session,
    user: User,
    report_id: str,
    *,
    include_archived: bool = False,
) -> MedicalReport:
    report = session.scalar(select(MedicalReport).where(MedicalReport.id == report_id))
    if report is None:
        raise ReportNotFoundError("Report not found.")
    patient = session.get(Patient, report.patient_id)
    if patient is None:
        raise ReportNotFoundError("Report not found.")
    roles = _role_names(user)
    if "administrator" not in roles and "clinician" not in roles:
        raise ReportAuthorizationError("Report access is not permitted for this account.")
    if "administrator" not in roles and patient.owner_user_id != user.id:
        raise ReportNotFoundError("Report not found.")
    if not include_archived and (report.deleted_at is not None or report.status == "archived"):
        raise ReportNotFoundError("Report not found.")
    return report


def _safe_audit_metadata(report: MedicalReport) -> dict[str, object]:
    return {
        "report_id": report.id,
        "patient_id": report.patient_id,
        "size_bytes": report.size_bytes,
        "media_type": report.media_type,
        "sha256": report.sha256,
        "status": report.status,
    }


def _remove_new_file(storage: ReportStorageService, stored: StoredReport) -> None:
    try:
        storage.delete(stored.storage_key)
    except Exception as cleanup_error:
        raise ReportPersistenceError(
            "Unable to complete report persistence safely; private-file reconciliation is required.",
            reconciliation_storage_key=stored.storage_key,
        ) from cleanup_error


def create_report(
    session: Session,
    *,
    user: User,
    patient_id: str,
    filename: str,
    source: bytes | bytearray | BinaryIO | Iterable[bytes],
    storage: ReportStorageService | None = None,
) -> MedicalReport:
    """Validate/store a file and stage its report metadata and audit event.

    The caller remains responsible for committing the SQLAlchemy transaction.
    If the database flush fails, this function removes only the file created by
    this call and raises. The caller owns commit/rollback; after a failed flush,
    the caller must roll back before reusing the session according to SQLAlchemy
    transaction semantics.
    """
    patient = _require_patient_for_creation(session, user, patient_id)
    selected_storage = storage or get_report_storage_service()
    stored = selected_storage.store(filename, source)

    with session.no_autoflush:
        duplicate = session.scalar(
            select(MedicalReport).where(
                MedicalReport.patient_id == patient.id,
                MedicalReport.sha256 == stored.sha256,
                MedicalReport.deleted_at.is_(None),
            )
        )
    if duplicate is not None:
        _remove_new_file(selected_storage, stored)
        raise DuplicateActiveReportError("An identical active report already exists for this patient.")

    report = MedicalReport(
        patient_id=patient.id,
        uploaded_by_user_id=user.id,
        original_filename=stored.original_filename,
        media_type=stored.media_type,
        storage_key=stored.storage_key,
        sha256=stored.sha256,
        size_bytes=stored.size_bytes,
        page_count=stored.page_count,
        status="uploaded",
    )
    session.add(report)
    try:
        # The model UUID default is assigned during flush, so flush before
        # creating an audit event that references the report ID.
        session.flush([report])
        audit_event = record_audit_event(
            session,
            actor_user_id=user.id,
            action="report.upload",
            entity_type="medical_report",
            entity_id=report.id,
            metadata=_safe_audit_metadata(report),
        )
        session.flush([audit_event])
    except Exception as persistence_error:
        _remove_new_file(selected_storage, stored)
        if isinstance(persistence_error, ReportPersistenceError):
            raise
        raise ReportPersistenceError("Unable to persist the medical report metadata.") from persistence_error
    return report


def get_report(session: Session, *, user: User, report_id: str) -> MedicalReport:
    """Return report metadata after enforcing ownership and role access."""
    return _require_report_access(session, user, report_id)


def list_reports(
    session: Session,
    *,
    user: User,
    patient_id: str,
    include_archived: bool = False,
) -> list[MedicalReport]:
    """List reports for one authorized patient, newest first."""
    patient = session.scalar(select(Patient).where(Patient.id == patient_id))
    if patient is None:
        raise ReportNotFoundError("Patient not found.")
    if "administrator" not in _role_names(user):
        if "clinician" not in _role_names(user):
            raise ReportAuthorizationError("Report access is not permitted for this account.")
        if patient.owner_user_id != user.id:
            raise ReportNotFoundError("Patient not found.")
    query = select(MedicalReport).where(MedicalReport.patient_id == patient.id)
    if not include_archived:
        query = query.where(MedicalReport.deleted_at.is_(None))
    return list(session.scalars(query.order_by(MedicalReport.created_at.desc())).all())


def archive_report(session: Session, *, user: User, report_id: str) -> MedicalReport:
    """Soft-archive an authorized report without deleting its private file."""
    report = _require_report_access(session, user, report_id, include_archived=True)
    if "clinician" not in _role_names(user) and not _is_administrator(user):
        raise ReportAuthorizationError("Report archival is not permitted for this account.")
    if report.deleted_at is None:
        report.deleted_at = datetime.now(timezone.utc)
        report.status = "archived"
        audit_event = record_audit_event(
            session,
            actor_user_id=user.id,
            action="report.archive",
            entity_type="medical_report",
            entity_id=report.id,
            metadata=_safe_audit_metadata(report),
        )
        try:
            session.flush([report, audit_event])
        except SQLAlchemyError as exc:
            raise ReportPersistenceError("Unable to archive the medical report.") from exc
    return report
