"""Authenticated clinical-record APIs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.auth.dependencies import current_user
from app.db.session import get_request_db_session
from app.models import (
    ClinicalRecord, ClinicalRecordLifecycleEvent, ClinicalValue,
    ClinicalValueVerificationEvent, CorrectionEvent, User,
)
from app.schemas.clinical_record import (
    ClinicalCorrectionHistoryItem,
    ClinicalCorrectionHistoryResponse,
    ClinicalCorrectionRequest,
    ClinicalCorrectionResponse,
    ClinicalRecordCreateRequest,
    ClinicalRecordListResponse,
    ClinicalRecordResponse,
    ClinicalRecordReviewResponse,
    RevisionRequest, VerifyValueRequest, FinalizeRequest,
    LifecycleHistoryResponse, LifecycleEventResponse,
    VerificationHistoryResponse, VerificationEventResponse,
)
from app.services.clinical_lifecycle_service import (
    LifecycleError, LifecyclePersistenceError,
    start_review, verify_value, complete_review, finalize_record,
)
from app.services.clinical_record_service import (
    ClinicalRecordConflictError,
    ClinicalRecordError,
    ClinicalRecordPersistenceError,
    create_clinical_record,
)
from app.services.clinical_review_service import (
    ClinicalCorrectionError,
    ClinicalCorrectionPersistenceError,
    correct_clinical_value,
)
from app.services.report_service import ReportServiceError, get_report


router = APIRouter(prefix="/api", tags=["clinical records"])


def _report_error(exc: ReportServiceError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


def _record_error(exc: ClinicalRecordError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


def _load_record(session: Session, record_id: str) -> ClinicalRecord | None:
    return session.scalar(
        select(ClinicalRecord)
        .options(selectinload(ClinicalRecord.values))
        .where(ClinicalRecord.id == record_id)
    )


def _load_authorized_record(session: Session, user: User, record_id: str) -> ClinicalRecord:
    record = _load_record(session, record_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clinical record not found.")
    try:
        get_report(session, user=user, report_id=record.report_id)
    except ReportServiceError as exc:
        raise _report_error(exc) from exc
    return record


def _correction_response(value: ClinicalValue, event: CorrectionEvent) -> ClinicalCorrectionResponse:
    return ClinicalCorrectionResponse(
        clinical_record_id=value.clinical_record_id,
        clinical_value_id=value.id,
        field_key=value.field_key,
        label=value.label,
        reviewed_value=value.reviewed_value,
        reviewed_unit=value.reviewed_unit,
        canonical_numeric_value=value.canonical_numeric_value,
        canonical_categorical_value=value.canonical_categorical_value,
        canonical_unit=value.canonical_unit,
        verification_status=value.verification_status,
        revision=value.clinical_record.revision,
        correction_event_id=event.id,
        corrected_at=event.created_at,
    )


def _history_item(event: CorrectionEvent) -> ClinicalCorrectionHistoryItem:
    value = event.clinical_value
    return ClinicalCorrectionHistoryItem(
        correction_event_id=event.id,
        clinical_value_id=event.clinical_value_id,
        field_key=value.field_key,
        previous_value=event.previous_value,
        previous_unit=event.previous_unit,
        new_value=event.new_value,
        new_unit=event.new_unit,
        reason=event.reason,
        corrected_by_user_id=event.corrected_by_user_id,
        created_at=event.created_at,
    )


@router.post(
    "/reports/{report_id}/clinical-records",
    response_model=ClinicalRecordResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_report_clinical_record(
    report_id: str,
    request: ClinicalRecordCreateRequest,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> ClinicalRecordResponse:
    try:
        record = create_clinical_record(
            session,
            user=user,
            report_id=report_id,
            ocr_result_id=request.ocr_result_id,
        )
    except ReportServiceError as exc:
        raise _report_error(exc) from exc
    except ClinicalRecordConflictError as exc:
        raise _record_error(exc) from exc
    except ClinicalRecordError as exc:
        raise _record_error(exc) from exc
    except ClinicalRecordPersistenceError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    loaded = _load_record(session, record.id)
    if loaded is None:
        raise HTTPException(status_code=500, detail="The clinical record could not be loaded safely.")
    return ClinicalRecordResponse.model_validate(loaded, from_attributes=True)


@router.get("/reports/{report_id}/clinical-records", response_model=ClinicalRecordListResponse)
def list_report_clinical_records(
    report_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> ClinicalRecordListResponse:
    try:
        get_report(session, user=user, report_id=report_id)
    except ReportServiceError as exc:
        raise _report_error(exc) from exc
    records = session.scalars(
        select(ClinicalRecord)
        .options(selectinload(ClinicalRecord.values))
        .where(ClinicalRecord.report_id == report_id)
        .order_by(ClinicalRecord.version.asc(), ClinicalRecord.created_at.asc(), ClinicalRecord.id.asc())
    ).all()
    return ClinicalRecordListResponse(
        report_id=report_id,
        records=[ClinicalRecordResponse.model_validate(record, from_attributes=True) for record in records],
    )


@router.get("/clinical-records/{record_id}", response_model=ClinicalRecordResponse)
def get_clinical_record(
    record_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> ClinicalRecordResponse:
    record = _load_record(session, record_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clinical record not found.")
    try:
        get_report(session, user=user, report_id=record.report_id)
    except ReportServiceError as exc:
        raise _report_error(exc) from exc
    return ClinicalRecordResponse.model_validate(record, from_attributes=True)


@router.get(
    "/clinical-records/{record_id}/review",
    response_model=ClinicalRecordReviewResponse,
)
def get_clinical_record_review(
    record_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> ClinicalRecordReviewResponse:
    """Return a persisted record in a read-only review representation."""
    record = _load_record(session, record_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clinical record not found.")
    try:
        # Keep report authorization as the single source of ownership,
        # administrator, reviewer and archived-report policy.
        get_report(session, user=user, report_id=record.report_id)
    except ReportServiceError as exc:
        raise _report_error(exc) from exc
    return ClinicalRecordReviewResponse.model_validate(record, from_attributes=True)


@router.patch(
    "/clinical-records/{record_id}/values/{value_id}",
    response_model=ClinicalCorrectionResponse,
)
def correct_record_value(
    record_id: str,
    value_id: str,
    request: ClinicalCorrectionRequest,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> ClinicalCorrectionResponse:
    """Persist one authenticated human correction through the service layer."""
    try:
        value = correct_clinical_value(
            session,
            clinical_record_id=record_id,
            clinical_value_id=value_id,
            user=user,
            corrected_value=request.reviewed_value,
            corrected_unit=request.reviewed_unit,
            reason=request.reason,
            expected_revision=request.expected_revision,
        )
    except ReportServiceError as exc:
        raise _report_error(exc) from exc
    except ClinicalCorrectionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except ClinicalCorrectionPersistenceError as exc:
        raise HTTPException(status_code=500, detail="The clinical correction could not be persisted safely.") from exc

    event = session.scalar(
        select(CorrectionEvent)
        .where(
            CorrectionEvent.clinical_value_id == value.id,
            CorrectionEvent.corrected_by_user_id == user.id,
        )
        .order_by(CorrectionEvent.created_at.desc(), CorrectionEvent.id.desc())
    )
    if event is None:
        raise HTTPException(status_code=500, detail="The clinical correction event could not be loaded safely.")
    return _correction_response(value, event)


def _lifecycle_error(exc: LifecycleError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


def _apply_lifecycle(operation, session: Session, **kwargs) -> ClinicalRecordReviewResponse:
    try:
        record = operation(session, **kwargs)
        session.refresh(record)
        return ClinicalRecordReviewResponse.model_validate(record, from_attributes=True)
    except ReportServiceError as exc:
        raise _report_error(exc) from exc
    except LifecycleError as exc:
        raise _lifecycle_error(exc) from exc
    except LifecyclePersistenceError as exc:
        raise HTTPException(status_code=500, detail="The clinical review change could not be persisted safely.") from exc


@router.post("/clinical-records/{record_id}/review/start", response_model=ClinicalRecordReviewResponse)
def start_record_review(record_id: str, request: RevisionRequest,
                        user: User = Depends(current_user),
                        session: Session = Depends(get_request_db_session)) -> ClinicalRecordReviewResponse:
    return _apply_lifecycle(start_review, session, record_id=record_id, user=user,
                            expected_revision=request.expected_revision)


@router.post("/clinical-records/{record_id}/values/{value_id}/verify", response_model=ClinicalRecordReviewResponse)
def verify_record_value(record_id: str, value_id: str, request: VerifyValueRequest,
                        user: User = Depends(current_user),
                        session: Session = Depends(get_request_db_session)) -> ClinicalRecordReviewResponse:
    value = None
    try:
        value = verify_value(session, record_id=record_id, value_id=value_id, user=user,
                             expected_revision=request.expected_revision, disposition=request.disposition)
        record = _load_record(session, record_id)
        return ClinicalRecordReviewResponse.model_validate(record, from_attributes=True)
    except ReportServiceError as exc:
        raise _report_error(exc) from exc
    except LifecycleError as exc:
        raise _lifecycle_error(exc) from exc
    except LifecyclePersistenceError as exc:
        raise HTTPException(status_code=500, detail="The clinical review change could not be persisted safely.") from exc


@router.post("/clinical-records/{record_id}/review/complete", response_model=ClinicalRecordReviewResponse)
def complete_record_review(record_id: str, request: RevisionRequest,
                           user: User = Depends(current_user),
                           session: Session = Depends(get_request_db_session)) -> ClinicalRecordReviewResponse:
    return _apply_lifecycle(complete_review, session, record_id=record_id, user=user,
                            expected_revision=request.expected_revision)


@router.post("/clinical-records/{record_id}/finalize", response_model=ClinicalRecordReviewResponse)
def finalize_clinical_record(record_id: str, request: FinalizeRequest,
                             user: User = Depends(current_user),
                             session: Session = Depends(get_request_db_session)) -> ClinicalRecordReviewResponse:
    return _apply_lifecycle(finalize_record, session, record_id=record_id, user=user,
                            expected_revision=request.expected_revision, confirmed=request.confirmed)


@router.get("/clinical-records/{record_id}/lifecycle", response_model=LifecycleHistoryResponse)
def clinical_record_lifecycle(record_id: str, user: User = Depends(current_user),
                               session: Session = Depends(get_request_db_session)) -> LifecycleHistoryResponse:
    _load_authorized_record(session, user, record_id)
    events = session.scalars(select(ClinicalRecordLifecycleEvent).where(
        ClinicalRecordLifecycleEvent.clinical_record_id == record_id
    ).order_by(ClinicalRecordLifecycleEvent.created_at, ClinicalRecordLifecycleEvent.id)).all()
    return LifecycleHistoryResponse(clinical_record_id=record_id,
                                    events=[LifecycleEventResponse.model_validate(e) for e in events])


@router.get("/clinical-records/{record_id}/values/{value_id}/verification-history", response_model=VerificationHistoryResponse)
def clinical_value_verification_history(record_id: str, value_id: str,
                                         user: User = Depends(current_user),
                                         session: Session = Depends(get_request_db_session)) -> VerificationHistoryResponse:
    _load_authorized_record(session, user, record_id)
    exists = session.scalar(select(ClinicalValue.id).where(
        ClinicalValue.id == value_id, ClinicalValue.clinical_record_id == record_id))
    if exists is None:
        raise HTTPException(status_code=404, detail="Clinical value not found.")
    events = session.scalars(select(ClinicalValueVerificationEvent).where(
        ClinicalValueVerificationEvent.clinical_value_id == value_id
    ).order_by(ClinicalValueVerificationEvent.created_at, ClinicalValueVerificationEvent.id)).all()
    return VerificationHistoryResponse(clinical_record_id=record_id, clinical_value_id=value_id,
                                       events=[VerificationEventResponse.model_validate(e) for e in events])


def _correction_history_query(session: Session, record_id: str, value_id: str | None = None):
    query = (
        select(CorrectionEvent)
        .join(CorrectionEvent.clinical_value)
        .options(joinedload(CorrectionEvent.clinical_value))
        .where(ClinicalValue.clinical_record_id == record_id)
    )
    if value_id is not None:
        query = query.where(CorrectionEvent.clinical_value_id == value_id)
    return query.order_by(CorrectionEvent.created_at.asc(), CorrectionEvent.id.asc())


@router.get(
    "/clinical-records/{record_id}/corrections",
    response_model=ClinicalCorrectionHistoryResponse,
)
def list_record_corrections(
    record_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> ClinicalCorrectionHistoryResponse:
    """Return the complete authorized correction history in chronological order."""
    _load_authorized_record(session, user, record_id)
    events = session.scalars(_correction_history_query(session, record_id)).unique().all()
    return ClinicalCorrectionHistoryResponse(
        clinical_record_id=record_id,
        corrections=[_history_item(event) for event in events],
    )


@router.get(
    "/clinical-records/{record_id}/values/{value_id}/corrections",
    response_model=ClinicalCorrectionHistoryResponse,
)
def list_value_corrections(
    record_id: str,
    value_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> ClinicalCorrectionHistoryResponse:
    """Return correction history for one value belonging to the record."""
    _load_authorized_record(session, user, record_id)
    value_exists = session.scalar(
        select(ClinicalValue.id).where(
            ClinicalValue.id == value_id,
            ClinicalValue.clinical_record_id == record_id,
        )
    )
    if value_exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clinical value not found.")
    events = session.scalars(_correction_history_query(session, record_id, value_id)).unique().all()
    return ClinicalCorrectionHistoryResponse(
        clinical_record_id=record_id,
        corrections=[_history_item(event) for event in events],
    )
