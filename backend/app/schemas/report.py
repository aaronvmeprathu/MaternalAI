from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ReportResponse(BaseModel):
    """Public report metadata; storage keys and filesystem paths are excluded."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    patient_id: str
    original_filename: str
    media_type: str
    sha256: str
    size_bytes: int
    page_count: int | None
    status: str
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ReportListResponse(BaseModel):
    reports: list[ReportResponse]
    total: int
    limit: int
    offset: int
    include_archived: bool
