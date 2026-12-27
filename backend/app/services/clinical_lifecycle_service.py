"""Authorized clinical review lifecycle operations; callers own transactions."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import (
    ClinicalRecord, ClinicalRecordLifecycleEvent, ClinicalValue,
    ClinicalValueVerificationEvent, CorrectionEvent, MedicalReport, User,
)
from app.services.audit_service import record_audit_event
from app.services.report_service import ReportNotFoundError, get_report


class LifecycleError(ValueError):
    status_code = 422


class LifecycleNotFound(LifecycleError):
    status_code = 404


class LifecycleForbidden(LifecycleError):
    status_code = 403


class LifecycleConflict(LifecycleError):
    status_code = 409


class LifecyclePersistenceError(RuntimeError):
    pass


ACCEPTED = {"verified_original", "verified_corrected", "verified_missing"}


def _owner_clinician(user: User, report: MedicalReport, session: Session) -> None:
    roles = {role.name for role in user.roles}
    if "clinician" not in roles or "administrator" in roles:
        raise LifecycleForbidden("Only the owning clinician may perform clinical review.")
    if report.patient.owner_user_id != user.id:
        raise LifecycleNotFound("Clinical record not found.")


def locked_record(session: Session, *, record_id: str, user: User, mutate: bool = True) -> tuple[MedicalReport, ClinicalRecord]:
    """Lock report before record, then recheck access and archive state."""
    with session.no_autoflush:
        report_id = session.scalar(select(ClinicalRecord.report_id).where(ClinicalRecord.id == record_id))
        if report_id is None:
            raise LifecycleNotFound("Clinical record not found.")
        try:
            get_report(session, user=user, report_id=report_id)
        except ReportNotFoundError as exc:
            raise LifecycleNotFound("Clinical record not found.") from exc
        report = session.scalar(
            select(MedicalReport).where(MedicalReport.id == report_id)
            .with_for_update().execution_options(populate_existing=True)
        )
        if report is None or report.deleted_at is not None or report.status == "archived":
            raise LifecycleNotFound("Clinical record not found.")
        try:
            get_report(session, user=user, report_id=report_id)
        except ReportNotFoundError as exc:
            raise LifecycleNotFound("Clinical record not found.") from exc
        if mutate:
            _owner_clinician(user, report, session)
        record = session.scalar(
            select(ClinicalRecord).where(ClinicalRecord.id == record_id, ClinicalRecord.report_id == report_id)
            .with_for_update().execution_options(populate_existing=True)
        )
        if record is None:
            raise LifecycleNotFound("Clinical record not found.")
        return report, record


def require_revision(record: ClinicalRecord, expected_revision: int | None) -> None:
    if expected_revision is not None and record.revision != expected_revision:
        raise LifecycleConflict("The clinical record has changed. Reload it before continuing.")


def _audit(session: Session, *, user: User, record: ClinicalRecord, action: str, value_id: str | None = None):
    metadata = {"clinical_record_id": record.id, "report_id": record.report_id,
                "status": record.status, "revision": record.revision}
    if value_id is not None:
        metadata["clinical_value_id"] = value_id
    return record_audit_event(session, actor_user_id=user.id, action=action,
                              entity_type="clinical_record", entity_id=record.id, metadata=metadata)


def _persist(session: Session, *objects) -> None:
    try:
        session.flush(list(objects))
    except SQLAlchemyError as exc:
        raise LifecyclePersistenceError("The clinical review change could not be persisted safely.") from exc


def _transition(session: Session, *, record: ClinicalRecord, user: User, action: str, new_status: str):
    previous = record.status
    record.status = new_status
    record.revision += 1
    event = ClinicalRecordLifecycleEvent(clinical_record_id=record.id, actor_user_id=user.id,
                                          action=action, previous_status=previous, new_status=new_status,
                                          created_at=datetime.now(timezone.utc))
    session.add(event)
    audit = _audit(session, user=user, record=record, action=f"clinical_record.{action}")
    _persist(session, record, event, audit)
    return record


def start_review(session: Session, *, record_id: str, user: User, expected_revision: int) -> ClinicalRecord:
    _, record = locked_record(session, record_id=record_id, user=user)
    require_revision(record, expected_revision)
    if record.status not in {"draft", "reviewed"}:
        raise LifecycleConflict("The clinical record cannot enter review from its current status.")
    record.reviewed_by_user_id = None
    record.reviewed_at = None
    return _transition(session, record=record, user=user, action="start_review", new_status="in_review")


def _has_canonical(value: ClinicalValue) -> bool:
    return value.canonical_numeric_value is not None or value.canonical_categorical_value is not None


def verify_value(session: Session, *, record_id: str, value_id: str, user: User,
                 expected_revision: int, disposition: str) -> ClinicalValue:
    _, record = locked_record(session, record_id=record_id, user=user)
    require_revision(record, expected_revision)
    if record.status != "in_review":
        raise LifecycleConflict("Field verification requires an active review.")
    if disposition not in ACCEPTED:
        raise LifecycleError("Unsupported verification disposition.")
    with session.no_autoflush:
        value = session.scalar(select(ClinicalValue).where(
            ClinicalValue.id == value_id, ClinicalValue.clinical_record_id == record.id
        ).with_for_update().execution_options(populate_existing=True))
        if value is None:
            raise LifecycleNotFound("Clinical value not found.")
        has_correction = session.scalar(select(CorrectionEvent.id).where(
            CorrectionEvent.clinical_value_id == value.id).limit(1)) is not None
    missing = value.reviewed_value is None and value.original_value is None and not _has_canonical(value)
    corrected_missing = has_correction and value.reviewed_value is None and not _has_canonical(value)
    if disposition == "verified_original" and (
        has_correction or value.reviewed_value is not None or value.original_value is None or not _has_canonical(value)
    ):
        raise LifecycleError("This field cannot be verified as its original value.")
    if disposition == "verified_corrected" and (
        not has_correction or value.reviewed_value is None or not _has_canonical(value)
    ):
        raise LifecycleError("This field has no valid corrected value to verify.")
    if disposition == "verified_missing" and not (missing or corrected_missing):
        raise LifecycleError("This field is not missing.")
    if value.verification_status == disposition and value.verified_by_user_id is not None:
        raise LifecycleConflict("This field already has that verification disposition.")
    previous = value.verification_status
    value.verification_status = disposition
    value.verified_by_user_id = user.id
    value.verified_at = datetime.now(timezone.utc)
    record.revision += 1
    event = ClinicalValueVerificationEvent(clinical_value_id=value.id, actor_user_id=user.id,
                                            previous_status=previous, new_status=disposition,
                                            created_at=datetime.now(timezone.utc))
    session.add(event)
    audit = _audit(session, user=user, record=record, action="clinical_value.verify", value_id=value.id)
    _persist(session, record, value, event, audit)
    return value


def _complete_values(session: Session, record: ClinicalRecord) -> None:
    with session.no_autoflush:
        values = session.scalars(select(ClinicalValue).where(ClinicalValue.clinical_record_id == record.id)).all()
    if not values or any(value.verification_status not in ACCEPTED for value in values):
        raise LifecycleConflict("Every clinical field needs an explicit accepted review disposition.")
    for value in values:
        if value.verification_status == "verified_original" and (
            value.original_value is None or value.reviewed_value is not None or not _has_canonical(value)
        ):
            raise LifecycleConflict("A verified field no longer matches its disposition.")
        if value.verification_status == "verified_corrected" and (
            value.reviewed_value is None or not _has_canonical(value)
        ):
            raise LifecycleConflict("A verified field no longer matches its disposition.")
        if value.verification_status == "verified_missing" and _has_canonical(value):
            raise LifecycleConflict("A verified missing field contains a canonical value.")


def complete_review(session: Session, *, record_id: str, user: User, expected_revision: int) -> ClinicalRecord:
    _, record = locked_record(session, record_id=record_id, user=user)
    require_revision(record, expected_revision)
    if record.status != "in_review":
        raise LifecycleConflict("Only an in-review clinical record can be completed.")
    _complete_values(session, record)
    record.reviewed_by_user_id = user.id
    record.reviewed_at = datetime.now(timezone.utc)
    return _transition(session, record=record, user=user, action="complete_review", new_status="reviewed")


def finalize_record(session: Session, *, record_id: str, user: User,
                    expected_revision: int, confirmed: bool) -> ClinicalRecord:
    _, record = locked_record(session, record_id=record_id, user=user)
    require_revision(record, expected_revision)
    if record.status != "reviewed":
        raise LifecycleConflict("Only a reviewed clinical record can be finalized.")
    if not confirmed:
        raise LifecycleError("Explicit finalization confirmation is required.")
    if record.reviewed_by_user_id is None or record.reviewed_at is None:
        raise LifecycleConflict("Review attribution is required before finalization.")
    _complete_values(session, record)
    record.finalized_by_user_id = user.id
    record.finalized_at = datetime.now(timezone.utc)
    return _transition(session, record=record, user=user, action="finalize", new_status="finalized")
