"""Persistence of a versioned clinical record from one selected OCR result."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import ClinicalRecord, ClinicalValue, MedicalReport, OCRResult, User
from app.services.audit_service import record_audit_event
from app.services.extraction_service import extract_fields
from app.services.processing_service import process_fields
from app.services.report_service import get_report


class ClinicalRecordError(ValueError):
    """Base error for safe clinical-record persistence failures."""

    status_code = 422


class ClinicalRecordConflictError(ClinicalRecordError):
    status_code = 409


class ClinicalRecordPersistenceError(RuntimeError):
    """Raised when the caller-owned transaction cannot persist the record."""

    status_code = 500


def _validate_extraction(extracted: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(extracted, dict) or not isinstance(extracted.get("fields"), list):
        raise ClinicalRecordError("The OCR extraction result has an invalid structure.")
    if not isinstance(extracted.get("field_count"), int) or not isinstance(extracted.get("missing_fields"), list):
        raise ClinicalRecordError("The OCR extraction result has an invalid structure.")

    fields: list[dict[str, Any]] = []
    keys: set[str] = set()
    for field in extracted["fields"]:
        if not isinstance(field, dict):
            raise ClinicalRecordError("The OCR extraction result contains an invalid field.")
        key = field.get("key")
        label = field.get("label")
        if not isinstance(key, str) or not key.strip() or not isinstance(label, str) or not label.strip():
            raise ClinicalRecordError("The OCR extraction result contains an invalid field.")
        if key in keys:
            raise ClinicalRecordError("The OCR extraction result contains duplicate field keys.")
        keys.add(key)
        fields.append(field)
    return fields


def _lock_authorized_report(session: Session, *, user: User, report_id: str) -> MedicalReport:
    # Reuse the established authorization and archived-report policy before
    # locking and doing any clinical-record work.
    get_report(session, user=user, report_id=report_id)
    with session.no_autoflush:
        report = session.scalar(
            select(MedicalReport).where(MedicalReport.id == report_id).with_for_update()
        )
    if report is None:
        # This should be unreachable after get_report(), but keeps the service
        # safe if the row is removed between the two statements.
        from app.services.report_service import ReportNotFoundError

        raise ReportNotFoundError("Report not found.")
    # Recheck authorization and active state after acquiring the row lock.
    return get_report(session, user=user, report_id=report.id)


def _next_version(session: Session, report_id: str) -> int:
    current = session.scalar(
        select(func.max(ClinicalRecord.version)).where(ClinicalRecord.report_id == report_id)
    )
    return int(current or 0) + 1


def _clinical_value_from_fields(
    record: ClinicalRecord,
    extracted: dict[str, Any],
    processed: dict[str, Any],
) -> ClinicalValue:
    verification_status = extracted.get("verification_status") or "unverified"
    if extracted["key"] in {"bmi", "hba1c", "blood_pressure"} and any(
        not str(issue).startswith("Converted ") for issue in (processed.get("issues") or [])
    ) and processed.get("status") != "missing":
        verification_status = "invalid_or_unresolved"
    return ClinicalValue(
        clinical_record_id=record.id,
        field_key=str(extracted["key"]),
        label=str(extracted["label"]),
        original_value=extracted.get("original_value", extracted.get("value")),
        original_unit=extracted.get("unit"),
        reviewed_value=None,
        reviewed_unit=None,
        canonical_numeric_value=processed.get("numeric_value"),
        canonical_categorical_value=processed.get("categorical_value"),
        canonical_unit=processed.get("unit"),
        source_text=extracted.get("source_text"),
        extraction_confidence=extracted.get("confidence"),
        # This is the extraction/review state supplied by the existing
        # extraction contract, never a human-verification assertion.
        verification_status=verification_status,
    )


def create_clinical_record(
    session: Session,
    *,
    user: User,
    report_id: str,
    ocr_result_id: str,
) -> ClinicalRecord:
    """Create one draft record from exactly one completed OCR result.

    The caller owns commit and rollback. This service only flushes the new
    record, values and audit event. After a database flush failure, the caller
    must roll back before reusing the session under normal SQLAlchemy rules.
    """
    report = _lock_authorized_report(session, user=user, report_id=report_id)
    with session.no_autoflush:
        ocr_result = session.scalar(
            select(OCRResult).where(
                OCRResult.id == ocr_result_id,
                OCRResult.report_id == report.id,
            )
        )
    if ocr_result is None:
        from app.services.report_service import ReportNotFoundError

        raise ReportNotFoundError("OCR result not found.")
    if ocr_result.status != "completed" or not ocr_result.extracted_text.strip():
        raise ClinicalRecordError("The selected OCR result is not available for clinical-record creation.")

    with session.no_autoflush:
        existing = session.scalar(
            select(ClinicalRecord).where(
                ClinicalRecord.report_id == report.id,
                ClinicalRecord.source_ocr_result_id == ocr_result.id,
            )
        )
        if existing is not None:
            raise ClinicalRecordConflictError("A clinical record already exists for this OCR result.")

        try:
            extracted_result = extract_fields(ocr_result.extracted_text)
            extracted_fields = _validate_extraction(extracted_result)
            processed_result = process_fields(extracted_fields, record_id=None)
        except ClinicalRecordError:
            raise
        except Exception as exc:
            raise ClinicalRecordError("The OCR result could not be converted into clinical fields safely.") from exc

    processed_fields = processed_result.get("fields")
    if not isinstance(processed_fields, list):
        raise ClinicalRecordError("The clinical processing result has an invalid structure.")
    processed_by_key: dict[str, dict[str, Any]] = {}
    for field in processed_fields:
        if not isinstance(field, dict) or not isinstance(field.get("key"), str):
            raise ClinicalRecordError("The clinical processing result contains an invalid field.")
        if field["key"] in processed_by_key:
            raise ClinicalRecordError("The clinical processing result contains duplicate field keys.")
        processed_by_key[field["key"]] = field
    if set(processed_by_key) != {field["key"] for field in extracted_fields}:
        raise ClinicalRecordError("The clinical processing result does not preserve all extracted fields.")

    version = _next_version(session, report.id)
    record = ClinicalRecord(
        report_id=report.id,
        source_ocr_result_id=ocr_result.id,
        version=version,
        status="draft",
    )
    session.add(record)
    try:
        session.flush([record])
        values = [
            _clinical_value_from_fields(record, field, processed_by_key[field["key"]])
            for field in extracted_fields
        ]
        session.add_all(values)
        audit_event = record_audit_event(
            session,
            actor_user_id=user.id,
            action="clinical_record.create",
            entity_type="clinical_record",
            entity_id=record.id,
            metadata={
                "report_id": report.id,
                "clinical_record_id": record.id,
                "source_ocr_result_id": ocr_result.id,
                "version": version,
                "status": record.status,
            },
        )
        session.flush([*values, audit_event])
    except IntegrityError as exc:
        raise ClinicalRecordConflictError("The clinical record could not be created without a duplicate version.") from exc
    except SQLAlchemyError as exc:
        raise ClinicalRecordPersistenceError("The clinical record could not be persisted safely.") from exc
    return record
