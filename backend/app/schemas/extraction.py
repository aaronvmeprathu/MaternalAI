from pydantic import BaseModel, Field


class ExtractionRequest(BaseModel):
    extracted_text: str = Field(min_length=1)


class ExtractedField(BaseModel):
    key: str
    label: str
    value: str | None = None
    original_value: str | None = None
    unit: str | None = None
    source_text: str | None = None
    confidence: str = "rule_match"
    verification_status: str = "unverified"


class ExtractionResponse(BaseModel):
    success: bool
    fields: list[ExtractedField]
    field_count: int
    missing_fields: list[str]


class ProcessingRequest(BaseModel):
    fields: list[ExtractedField]
    record_id: str | None = None


class ProcessedField(BaseModel):
    key: str
    label: str
    original_value: str | None = None
    value: str | None = None
    numeric_value: float | None = None
    unit: str | None = None
    categorical_value: int | None = None
    status: str
    issues: list[str]
    corrected: bool = False


class ProcessingSummary(BaseModel):
    missing_count: int
    completeness_percent: float
    duplicate_keys: list[str]
    inconsistent_values: list[str]
    incomplete: bool
    duplicate_record: bool = False


class ProcessingResponse(BaseModel):
    success: bool
    fields: list[ProcessedField]
    summary: ProcessingSummary
