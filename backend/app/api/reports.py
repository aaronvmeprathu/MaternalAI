"""Authenticated medical report management routes."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.auth.dependencies import current_user
from app.db.session import get_request_db_session
from app.models import MedicalReport, User
from app.schemas.report import ReportListResponse, ReportResponse
from app.schemas.persisted_ocr import (
    PersistedOCRAttemptMetadata,
    PersistedOCRHistoryResponse,
    PersistedOCRResponse,
    PersistedOCRTextResponse,
    PersistedExtractionResponse,
)
from app.services.persisted_ocr_service import (
    PersistedOCRPersistenceError,
    PersistedOCRUnavailableError,
    extract_persisted_ocr_fields,
    get_persisted_ocr_text,
    list_persisted_ocr_attempts,
    process_persisted_report,
)
from app.services.report_service import (
    ReportServiceError,
    archive_report,
    create_report,
    get_report,
    list_reports,
)
from app.services.report_storage_service import (
    ReportStorageError,
    ReportStorageService,
    ReportUploadValidationError,
    get_report_storage_service,
)


router = APIRouter(prefix="/api", tags=["medical reports"])
_DOWNLOAD_CHUNK_SIZE = 1024 * 1024


def _service_error(exc: ReportServiceError) -> HTTPException:
    # Only the generic public detail is returned. Internal exception
    # attributes, including reconciliation storage keys, are never serialized.
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


def _storage_error(exc: ReportStorageError) -> HTTPException:
    message = str(exc)
    response_status = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE if "too large" in message.lower() else status.HTTP_400_BAD_REQUEST
    return HTTPException(status_code=response_status, detail=message)


def _safe_download_name(filename: str, media_type: str) -> str:
    """Return a header-safe display name with an extension from trusted metadata."""
    extension = {
        "application/pdf": ".pdf",
        "image/png": ".png",
        "image/jpeg": ".jpg",
    }.get(media_type, ".bin")
    raw_name = (filename or "").replace("\\", "_").replace("/", "_")
    normalized = unicodedata.normalize("NFKC", raw_name)
    safe_chars: list[str] = []
    for character in normalized:
        category = unicodedata.category(character)
        if category.startswith("C"):
            continue
        if character.isalnum() or character in {" ", ".", "_", "-", "(", ")"}:
            safe_chars.append(character)
        else:
            safe_chars.append("_")
    cleaned = re.sub(r"\.{2,}", ".", "".join(safe_chars)).strip(" ._")
    stem = cleaned.rsplit(".", 1)[0] if "." in cleaned else cleaned
    stem = stem.strip(" ._")[:180]
    return f"{stem or 'medical-report'}{extension}"


def _stream_file(file_handle) -> Iterator[bytes]:
    try:
        while True:
            chunk = file_handle.read(_DOWNLOAD_CHUNK_SIZE)
            if not chunk:
                break
            yield chunk
    finally:
        file_handle.close()


@router.post("/reports/{report_id}/ocr", response_model=PersistedOCRResponse)
def process_report_ocr(
    report_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
    storage: ReportStorageService = Depends(get_report_storage_service),
) -> PersistedOCRResponse:
    try:
        outcome = process_persisted_report(
            session,
            user=user,
            report_id=report_id,
            storage=storage,
        )
    except ReportServiceError as exc:
        raise _service_error(exc) from exc
    except PersistedOCRPersistenceError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return PersistedOCRResponse.model_validate(outcome, from_attributes=True)


@router.get("/reports/{report_id}/ocr", response_model=PersistedOCRHistoryResponse)
def ocr_history(
    report_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> PersistedOCRHistoryResponse:
    try:
        attempts = list_persisted_ocr_attempts(session, user=user, report_id=report_id)
    except ReportServiceError as exc:
        raise _service_error(exc) from exc
    return PersistedOCRHistoryResponse(
        report_id=report_id,
        attempts=[
            PersistedOCRAttemptMetadata(
                ocr_result_id=item.id,
                attempt_number=item.attempt_number,
                status=item.status,
                engine_name=item.engine_name,
                page_count=item.page_count,
                character_count=item.character_count,
                created_at=item.created_at,
            )
            for item in attempts
        ],
    )


@router.get("/reports/{report_id}/ocr/{ocr_result_id}", response_model=PersistedOCRTextResponse)
def ocr_text(
    report_id: str,
    ocr_result_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> PersistedOCRTextResponse:
    try:
        result = get_persisted_ocr_text(
            session,
            user=user,
            report_id=report_id,
            ocr_result_id=ocr_result_id,
        )
    except ReportServiceError as exc:
        raise _service_error(exc) from exc
    except PersistedOCRUnavailableError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except PersistedOCRPersistenceError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return PersistedOCRTextResponse(
        report_id=result.report_id,
        ocr_result_id=result.id,
        attempt_number=result.attempt_number,
        status=result.status,
        engine_name=result.engine_name,
        page_count=result.page_count,
        character_count=result.character_count,
        created_at=result.created_at,
        extracted_text=result.extracted_text,
    )


@router.post("/reports/{report_id}/ocr/{ocr_result_id}/extract", response_model=PersistedExtractionResponse)
def extract_persisted_report_fields(
    report_id: str,
    ocr_result_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> ExtractionResponse:
    try:
        extracted = extract_persisted_ocr_fields(
            session,
            user=user,
            report_id=report_id,
            ocr_result_id=ocr_result_id,
        )
    except ReportServiceError as exc:
        raise _service_error(exc) from exc
    except PersistedOCRUnavailableError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except PersistedOCRPersistenceError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return PersistedExtractionResponse(**extracted)


@router.post("/patients/{patient_id}/reports", response_model=ReportResponse, status_code=status.HTTP_201_CREATED)
async def upload_patient_report(
    patient_id: str,
    file: UploadFile = File(...),
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
    storage: ReportStorageService = Depends(get_report_storage_service),
) -> ReportResponse:
    try:
        report = create_report(
            session,
            user=user,
            patient_id=patient_id,
            filename=file.filename or "",
            source=file.file,
            storage=storage,
        )
        return report
    except ReportServiceError as exc:
        raise _service_error(exc) from exc
    except ReportUploadValidationError as exc:
        raise _storage_error(exc) from exc
    except ReportStorageError as exc:
        raise _storage_error(exc) from exc
    except OSError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Private report storage is unavailable.") from exc
    finally:
        await file.close()


@router.get("/patients/{patient_id}/reports", response_model=ReportListResponse)
def list_patient_reports(
    patient_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    include_archived: bool = Query(default=False),
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> ReportListResponse:
    try:
        all_reports = list_reports(
            session,
            user=user,
            patient_id=patient_id,
            include_archived=include_archived,
        )
    except ReportServiceError as exc:
        raise _service_error(exc) from exc
    return ReportListResponse(
        reports=all_reports[offset : offset + limit],
        total=len(all_reports),
        limit=limit,
        offset=offset,
        include_archived=include_archived,
    )


@router.get("/reports/{report_id}", response_model=ReportResponse)
def report_metadata(
    report_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> ReportResponse:
    try:
        return get_report(session, user=user, report_id=report_id)
    except ReportServiceError as exc:
        raise _service_error(exc) from exc


@router.get("/reports/{report_id}/download")
def download_report(
    report_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
    storage: ReportStorageService = Depends(get_report_storage_service),
) -> StreamingResponse:
    try:
        report = get_report(session, user=user, report_id=report_id)
        file_handle = storage.open_for_read(report.storage_key)
    except ReportServiceError as exc:
        raise _service_error(exc) from exc
    except ReportStorageError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report file not found.")
    except OSError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Private report storage is unavailable.") from exc

    safe_name = _safe_download_name(report.original_filename, report.media_type)
    ascii_name = unicodedata.normalize("NFKD", safe_name).encode("ascii", "ignore").decode("ascii")
    ascii_name = re.sub(r"[^A-Za-z0-9._()-]", "_", ascii_name) or "medical-report.bin"
    headers = {
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(safe_name, safe='')}",
    }
    return StreamingResponse(_stream_file(file_handle), media_type=report.media_type, headers=headers)


@router.delete("/reports/{report_id}", response_model=ReportResponse)
def archive_medical_report(
    report_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> ReportResponse:
    try:
        return archive_report(session, user=user, report_id=report_id)
    except ReportServiceError as exc:
        raise _service_error(exc) from exc
