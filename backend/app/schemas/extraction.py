from pydantic import BaseModel, Field


class ExtractionRequest(BaseModel):
    extracted_text: str = Field(min_length=1)


class ExtractedField(BaseModel):
    key: str
    label: str
    value: str | None = None
    unit: str | None = None
    source_text: str | None = None
    confidence: str = "rule_match"
    verification_status: str = "unverified"


class ExtractionResponse(BaseModel):
    success: bool
    fields: list[ExtractedField]
    field_count: int
    missing_fields: list[str]
