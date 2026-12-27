"""Pure helpers that preserve OCR, human review, and canonical values separately."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import (
    AuditLog, ClinicalRecord, ClinicalRecordLifecycleEvent, ClinicalValue,
    ClinicalValueVerificationEvent, CorrectionEvent, User,
)
from app.services.clinical_lifecycle_service import locked_record, require_revision
from app.services.audit_service import record_audit_event
from app.services.processing_service import process_fields
from app.services.report_service import ReportNotFoundError, get_report


def create_review_state(field: Mapping[str, object]) -> dict:
    original_value = field.get("original_value", field.get("value"))
    original_unit = field.get("unit")
    return {
        "key": field.get("key"),
        "label": field.get("label"),
        "source_text": field.get("source_text"),
        "original": {"value": original_value, "unit": original_unit},
        "reviewed": {"value": field.get("value"), "unit": field.get("unit")},
        "canonical": None,
        "correction_history": [],
    }


def apply_human_correction(state: Mapping[str, object], value: object, unit: str | None, reason: str) -> dict:
    if not reason.strip():
        raise ValueError("A reason is required for a human correction.")
    updated = deepcopy(dict(state))
    reviewed = dict(updated.get("reviewed") or {})
    updated.setdefault("correction_history", []).append({
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "previous_value": reviewed.get("value"),
        "previous_unit": reviewed.get("unit"),
        "new_value": value,
        "new_unit": unit,
        "reason": reason.strip(),
    })
    updated["reviewed"] = {"value": value, "unit": unit}
    updated["canonical"] = None
    return updated


class ClinicalCorrectionError(ValueError):
    """Safe validation or authorization failure during a correction."""

    status_code = 422


class ClinicalCorrectionNotFoundError(ClinicalCorrectionError):
    status_code = 404


class ClinicalCorrectionConflictError(ClinicalCorrectionError):
    status_code = 409


class ClinicalCorrectionPersistenceError(RuntimeError):
    """Raised when the caller-owned transaction cannot persist a correction."""

    status_code = 500


_FINALIZED_STATUS = "finalized"
_EDITABLE_STATUSES = {"draft", "in_review", "reviewed"}


def _unit_token(unit: str | None) -> str | None:
    if unit is None:
        return None
    token = "".join(unit.strip().lower().split())
    return token.replace("Â°", "°")


_SUPPORTED_UNITS: dict[str, set[str | None]] = {
    "age": {"year", "years", "yr", "yrs"},
    "gestational_age": {"week", "weeks", "wk", "wks"},
    "blood_pressure": {"mmhg"},
    "pulse": {"beats/min", "beat/min", "bpm"},
    "temperature": {"c", "°c", "celsius", "f", "°f", "fahrenheit"},
    "haemoglobin": {"g/dl"},
    "fasting_blood_glucose": {"mg/dl"},
    "weight": {"kg", "kilogram", "kilograms", "lb", "lbs", "pound", "pounds"},
    "bmi": {"kg/m²", "kg/m2"},
    "hba1c": {"%", "percent", "mmol/mol"},
    "urine_protein": {None},
    "urine_glucose": {None},
}


def _validate_correction_unit(field_key: str, unit: str | None) -> None:
    if field_key not in _SUPPORTED_UNITS:
        # Unknown fields are preserved by the record, but this service cannot
        # safely infer their unit semantics or canonical representation.
        raise ClinicalCorrectionError("This clinical field does not support safe correction validation.")
    if _unit_token(unit) not in {_unit_token(value) for value in _SUPPORTED_UNITS[field_key]}:
        raise ClinicalCorrectionError("The supplied unit is not supported for this clinical field.")


def _load_locked_record(session: Session, record_id: str) -> ClinicalRecord:
    record = session.scalar(
        select(ClinicalRecord).where(ClinicalRecord.id == record_id).with_for_update()
    )
    if record is None:
        raise ClinicalCorrectionNotFoundError("Clinical record not found.")
    return record


def _load_value(
    session: Session,
    record: ClinicalRecord,
    *,
    field_key: str | None,
    clinical_value_id: str | None,
) -> ClinicalValue:
    if (field_key is None) == (clinical_value_id is None):
        raise ClinicalCorrectionError("Provide exactly one clinical field key or value ID.")
    statement = select(ClinicalValue).where(ClinicalValue.clinical_record_id == record.id)
    if clinical_value_id is not None:
        statement = statement.where(ClinicalValue.id == clinical_value_id)
    else:
        statement = statement.where(ClinicalValue.field_key == field_key)
    value = session.scalar(statement)
    if value is None:
        raise ClinicalCorrectionNotFoundError("Clinical value not found.")
    return value


def _processed_correction(field: ClinicalValue, value: str | None, unit: str | None) -> dict[str, Any]:
    _validate_correction_unit(field.field_key, unit)
    corrected = None if value is None else value.strip()
    processing_value = corrected
    # The existing processing helpers detect temperature/weight conversions
    # from the value text. Keep the public correction representation separate,
    # but provide the helper the explicit unit it needs for safe conversion.
    if corrected is not None and field.field_key == "temperature" and _unit_token(unit) in {"f", "°f", "fahrenheit"}:
        processing_value = f"{corrected} F"
    if corrected is not None and field.field_key == "weight" and _unit_token(unit) in {"lb", "lbs", "pound", "pounds"}:
        processing_value = f"{corrected} lb"
    processed = process_fields([
        {
            "key": field.field_key,
            "label": field.label,
            "original_value": field.original_value,
            "value": processing_value,
            "unit": unit,
        }
    ])
    fields = processed.get("fields")
    if not isinstance(fields, list) or len(fields) != 1 or not isinstance(fields[0], dict):
        raise ClinicalCorrectionError("The corrected clinical value could not be validated safely.")
    result = fields[0]
    if result.get("status") == "missing":
        # An explicit missing value is preserved as missing; it is never
        # replaced with a guessed or normal value.
        return result
    validation_issues = [
        issue for issue in (result.get("issues") or [])
        if not str(issue).startswith("Converted ")
    ]
    if validation_issues:
        raise ClinicalCorrectionError("The corrected clinical value failed validation.")
    return result


def correct_clinical_value(
    session: Session,
    *,
    clinical_record_id: str,
    user: User,
    corrected_value: str | None,
    corrected_unit: str | None,
    reason: str,
    field_key: str | None = None,
    clinical_value_id: str | None = None,
    expected_revision: int | None = None,
) -> ClinicalValue:
    """Persist one human correction without owning the caller transaction.

    The clinical record is locked before the value is loaded. The value,
    correction event and metadata-only audit event are flushed together. The
    caller must commit or roll back; this function never does either.
    """
    if not isinstance(reason, str) or not reason.strip():
        raise ClinicalCorrectionError("A correction reason is required.")
    # Report -> record -> value is the shared lock order for corrections,
    # verification and finalization. API callers must provide the revision so
    # stale correction forms are rejected before persistence.
    from app.services.clinical_lifecycle_service import LifecycleNotFound, LifecycleConflict
    try:
        _, record = locked_record(session, record_id=clinical_record_id, user=user, mutate=False)
        require_revision(record, expected_revision)
    except LifecycleNotFound as exc:
        raise ClinicalCorrectionNotFoundError("Clinical record not found.") from exc
    except LifecycleConflict as exc:
        raise ClinicalCorrectionConflictError(str(exc)) from exc

    if record.status == _FINALIZED_STATUS:
        raise ClinicalCorrectionConflictError("Finalized clinical records cannot be corrected.")
    if record.status not in _EDITABLE_STATUSES:
        raise ClinicalCorrectionConflictError("The clinical record status does not allow correction.")

    with session.no_autoflush:
        value = _load_value(
            session,
            record,
            field_key=field_key,
            clinical_value_id=clinical_value_id,
        )
        value = session.scalar(
            select(ClinicalValue).where(ClinicalValue.id == value.id)
            .with_for_update().execution_options(populate_existing=True)
        )
    processed = _processed_correction(value, corrected_value, corrected_unit)
    previous_value = value.reviewed_value
    previous_unit = value.reviewed_unit
    value.reviewed_value = None if corrected_value is None else corrected_value.strip()
    value.reviewed_unit = corrected_unit
    value.canonical_numeric_value = processed.get("numeric_value")
    value.canonical_categorical_value = processed.get("categorical_value")
    value.canonical_unit = None if processed.get("status") == "missing" else processed.get("unit")
    previous_status = value.verification_status
    value.verification_status = "missing" if processed.get("status") == "missing" else "corrected"
    value.verified_by_user_id = None
    value.verified_at = None
    record.revision += 1
    extra = []
    if previous_status in {"verified_original", "verified_corrected", "verified_missing"}:
        invalidation = ClinicalValueVerificationEvent(
            clinical_value_id=value.id, actor_user_id=user.id,
            previous_status=previous_status, new_status=value.verification_status,
            created_at=datetime.now(timezone.utc),
        )
        session.add(invalidation)
        extra.append(invalidation)
    if record.status == "reviewed":
        record.status = "in_review"
        record.reviewed_by_user_id = None
        record.reviewed_at = None
        lifecycle = ClinicalRecordLifecycleEvent(
            clinical_record_id=record.id, actor_user_id=user.id,
            action="correction_reopen", previous_status="reviewed", new_status="in_review",
            created_at=datetime.now(timezone.utc),
        )
        session.add(lifecycle)
        extra.append(lifecycle)

    event = CorrectionEvent(
        clinical_value_id=value.id,
        corrected_by_user_id=user.id,
        previous_value=previous_value,
        previous_unit=previous_unit,
        new_value=value.reviewed_value,
        new_unit=value.reviewed_unit,
        reason=reason.strip(),
    )
    session.add(event)
    audit = record_audit_event(
        session,
        actor_user_id=user.id,
        action="clinical_value.correct",
        entity_type="clinical_value",
        entity_id=value.id,
        metadata={
            "clinical_record_id": record.id,
            "clinical_value_id": value.id,
            "report_id": record.report_id,
            "status": record.status,
        },
    )
    try:
        session.flush([record, value, event, audit, *extra])
    except SQLAlchemyError as exc:
        raise ClinicalCorrectionPersistenceError("The clinical correction could not be persisted safely.") from exc
    return value


apply_clinical_correction = correct_clinical_value
