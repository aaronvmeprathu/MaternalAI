"""Orchestration for OCR of an already-persisted medical report."""

from __future__ import annotations

from dataclasses import dataclass
from typing import BinaryIO

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import MedicalReport, OCRResult, User
from app.services.audit_service import record_audit_event
from app.services.extraction_service import extract_fields
from app.services.ocr_service import OCRValidationError, process_report
from app.services.report_service import get_report
from app.services.report_storage_service import ReportStorageError, ReportStorageService, get_report_storage_service


class PersistedOCRPersistenceError(RuntimeError):
    """Raised when an OCR attempt cannot be safely persisted."""

    status_code = 500


class PersistedOCRUnavailableError(ValueError):
    """Raised when an OCR attempt cannot provide text or extraction input."""

    status_code = 409


@dataclass(frozen=True)
class PersistedOCROutcome:
    """Safe metadata for an OCR attempt; OCR text is intentionally omitted."""

    report_id: str
    ocr_result_id: str
    attempt_number: int
    status: str
    page_count: int | None
    character_count: int
    created_at: object


def _outcome(result: OCRResult) -> PersistedOCROutcome:
    return PersistedOCROutcome(
        report_id=result.report_id,
        ocr_result_id=result.id,
        attempt_number=result.attempt_number,
        status=result.status,
        page_count=result.page_count,
        character_count=result.character_count,
        created_at=result.created_at,
    )


def _audit_metadata(result: OCRResult) -> dict[str, object]:
    return {
        "report_id": result.report_id,
        "ocr_result_id": result.id,
        "attempt_number": result.attempt_number,
        "status": result.status,
        "page_count": result.page_count,
        "character_count": result.character_count,
    }


def _next_attempt_number(session: Session, report_id: str) -> int:
    current = session.scalar(
        select(func.max(OCRResult.attempt_number)).where(OCRResult.report_id == report_id)
    )
    return int(current or 0) + 1


def _reserve_attempt(session: Session, *, report_id: str) -> OCRResult:
    """Reserve an attempt while holding the report row lock where supported.

    PostgreSQL serializes concurrent callers for the same report through the
    row lock. The existing unique constraint remains the final guard on
    databases where row-level locking is unavailable or ignored.
    """
    with session.no_autoflush:
        session.execute(
            select(MedicalReport.id).where(MedicalReport.id == report_id).with_for_update()
        )
        attempt_number = _next_attempt_number(session, report_id)
    attempt = OCRResult(
        report_id=report_id,
        attempt_number=attempt_number,
        engine_name="tesseract-pymupdf",
        status="processing",
        extracted_text="",
        character_count=0,
        page_count=None,
    )
    session.add(attempt)
    try:
        session.flush([attempt])
    except IntegrityError as exc:
        raise PersistedOCRPersistenceError(
            "The OCR attempt could not be allocated safely. Retry the request."
        ) from exc
    return attempt


def _persist_failure(session: Session, *, result: OCRResult, actor_user_id: str) -> PersistedOCROutcome:
    result.status = "failed"
    result.extracted_text = ""
    result.character_count = 0
    result.page_count = None
    event = record_audit_event(
        session,
        actor_user_id=actor_user_id,
        action="ocr.process",
        entity_type="ocr_result",
        entity_id=result.id,
        metadata=_audit_metadata(result),
    )
    try:
        session.flush([result, event])
    except SQLAlchemyError as exc:
        raise PersistedOCRPersistenceError("The OCR attempt could not be persisted safely.") from exc
    return _outcome(result)


def process_persisted_report(
    session: Session,
    *,
    user: User,
    report_id: str,
    storage: ReportStorageService | None = None,
) -> PersistedOCROutcome:
    """Run OCR for an authorized active report without committing the session.

    Authorization is completed before private storage is opened. The caller
    owns commit and rollback for the surrounding transaction.
    """
    report = get_report(session, user=user, report_id=report_id)
    selected_storage = storage or get_report_storage_service()
    attempt = _reserve_attempt(session, report_id=report.id)

    try:
        with selected_storage.open_for_read(report.storage_key) as source:
            content = source.read()
        processed = process_report(report.original_filename, content)
    except (OCRValidationError, ReportStorageError, OSError):
        return _persist_failure(session, result=attempt, actor_user_id=user.id)
    except Exception as exc:
        raise PersistedOCRPersistenceError("The OCR attempt could not be completed safely.") from exc

    attempt.status = "completed"
    attempt.extracted_text = str(processed["extracted_text"])
    attempt.character_count = int(processed["character_count"])
    attempt.page_count = int(processed["page_count"])
    event = record_audit_event(
        session,
        actor_user_id=user.id,
        action="ocr.process",
        entity_type="ocr_result",
        entity_id=attempt.id,
        metadata=_audit_metadata(attempt),
    )
    try:
        session.flush([attempt, event])
    except SQLAlchemyError as exc:
        raise PersistedOCRPersistenceError("The OCR result could not be persisted safely.") from exc
    return _outcome(attempt)


def _authorized_ocr_result(
    session: Session,
    *,
    user: User,
    report_id: str,
    ocr_result_id: str,
) -> OCRResult:
    # Authorization and archived-report policy are evaluated before querying
    # or returning OCR text.
    get_report(session, user=user, report_id=report_id)
    result = session.scalar(
        select(OCRResult).where(
            OCRResult.id == ocr_result_id,
            OCRResult.report_id == report_id,
        )
    )
    if result is None:
        from app.services.report_service import ReportNotFoundError

        raise ReportNotFoundError("OCR result not found.")
    return result


def list_persisted_ocr_attempts(session: Session, *, user: User, report_id: str) -> list[OCRResult]:
    get_report(session, user=user, report_id=report_id)
    return list(
        session.scalars(
            select(OCRResult)
            .where(OCRResult.report_id == report_id)
            .order_by(OCRResult.attempt_number.asc(), OCRResult.created_at.asc(), OCRResult.id.asc())
        ).all()
    )


def get_persisted_ocr_text(
    session: Session,
    *,
    user: User,
    report_id: str,
    ocr_result_id: str,
) -> OCRResult:
    result = _authorized_ocr_result(
        session,
        user=user,
        report_id=report_id,
        ocr_result_id=ocr_result_id,
    )
    if result.status != "completed" or not result.extracted_text.strip():
        raise PersistedOCRUnavailableError("OCR text is unavailable for this attempt.")
    event = record_audit_event(
        session,
        actor_user_id=user.id,
        action="ocr.text.read",
        entity_type="ocr_result",
        entity_id=result.id,
        metadata={
            "report_id": result.report_id,
            "ocr_result_id": result.id,
            "status": result.status,
            "character_count": result.character_count,
        },
    )
    try:
        session.flush([event])
    except SQLAlchemyError as exc:
        raise PersistedOCRPersistenceError("The OCR text access event could not be recorded safely.") from exc
    return result


def extract_persisted_ocr_fields(
    session: Session,
    *,
    user: User,
    report_id: str,
    ocr_result_id: str,
) -> dict[str, object]:
    result = get_persisted_ocr_text(
        session,
        user=user,
        report_id=report_id,
        ocr_result_id=ocr_result_id,
    )
    try:
        extracted = extract_fields(result.extracted_text)
    except Exception as exc:
        raise PersistedOCRUnavailableError("The OCR text could not be extracted safely.") from exc

    event = record_audit_event(
        session,
        actor_user_id=user.id,
        action="ocr.extract",
        entity_type="ocr_result",
        entity_id=result.id,
        metadata={
            "report_id": result.report_id,
            "ocr_result_id": result.id,
            "field_count": extracted["field_count"],
            "missing_count": len(extracted["missing_fields"]),
        },
    )
    try:
        session.flush([event])
    except SQLAlchemyError as exc:
        raise PersistedOCRPersistenceError("The OCR extraction event could not be recorded safely.") from exc
    return {
        "report_id": report_id,
        "ocr_result_id": ocr_result_id,
        **extracted,
    }
