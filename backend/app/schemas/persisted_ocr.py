from datetime import datetime

from pydantic import BaseModel

from app.schemas.extraction import ExtractedField


class PersistedOCRResponse(BaseModel):
    report_id: str
    ocr_result_id: str
    attempt_number: int
    status: str
    page_count: int | None
    character_count: int
    created_at: datetime


class PersistedOCRAttemptMetadata(BaseModel):
    ocr_result_id: str
    attempt_number: int
    status: str
    engine_name: str
    page_count: int | None
    character_count: int
    created_at: datetime


class PersistedOCRHistoryResponse(BaseModel):
    report_id: str
    attempts: list[PersistedOCRAttemptMetadata]


class PersistedOCRTextResponse(PersistedOCRAttemptMetadata):
    report_id: str
    extracted_text: str


class PersistedExtractionResponse(BaseModel):
    report_id: str
    ocr_result_id: str
    success: bool
    fields: list[ExtractedField]
    field_count: int
    missing_fields: list[str]
