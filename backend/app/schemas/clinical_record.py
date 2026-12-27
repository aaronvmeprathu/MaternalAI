from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ClinicalRecordCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ocr_result_id: str


class ClinicalValueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    field_key: str
    label: str
    original_value: str | None
    original_unit: str | None
    reviewed_value: str | None
    reviewed_unit: str | None
    canonical_numeric_value: float | None
    canonical_categorical_value: int | None
    canonical_unit: str | None
    source_text: str | None
    extraction_confidence: str | None
    verification_status: str
    verified_at: datetime | None = None


class ClinicalRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    report_id: str
    source_ocr_result_id: str | None
    version: int
    status: str
    revision: int
    reviewed_at: datetime | None
    finalized_at: datetime | None = None
    created_at: datetime
    values: list[ClinicalValueResponse]


class ClinicalRecordListResponse(BaseModel):
    report_id: str
    records: list[ClinicalRecordResponse]


class ClinicalRecordReviewResponse(ClinicalRecordResponse):
    """Read-only clinical record representation for human review."""


class ClinicalCorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewed_value: str | None = None
    reviewed_unit: str | None = None
    reason: str
    expected_revision: int = Field(ge=1)


class ClinicalCorrectionResponse(BaseModel):
    clinical_record_id: str
    clinical_value_id: str
    field_key: str
    label: str
    reviewed_value: str | None
    reviewed_unit: str | None
    canonical_numeric_value: float | None
    canonical_categorical_value: int | None
    canonical_unit: str | None
    verification_status: str
    revision: int
    correction_event_id: str
    corrected_at: datetime


class ClinicalCorrectionHistoryItem(BaseModel):
    correction_event_id: str
    clinical_value_id: str
    field_key: str
    previous_value: str | None
    previous_unit: str | None
    new_value: str | None
    new_unit: str | None
    reason: str
    corrected_by_user_id: str
    created_at: datetime


class ClinicalCorrectionHistoryResponse(BaseModel):
    clinical_record_id: str
    corrections: list[ClinicalCorrectionHistoryItem]


class RevisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_revision: int = Field(ge=1)


class VerifyValueRequest(RevisionRequest):
    disposition: str


class FinalizeRequest(RevisionRequest):
    confirmed: bool


class LifecycleEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    action: str
    previous_status: str | None
    new_status: str
    actor_user_id: str
    created_at: datetime


class LifecycleHistoryResponse(BaseModel):
    clinical_record_id: str
    events: list[LifecycleEventResponse]


class VerificationEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    previous_status: str | None
    new_status: str
    actor_user_id: str
    created_at: datetime


class VerificationHistoryResponse(BaseModel):
    clinical_record_id: str
    clinical_value_id: str
    events: list[VerificationEventResponse]
