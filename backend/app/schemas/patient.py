from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _clean_required(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Value must not be blank.")
    return cleaned


class PatientCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_reference: str = Field(min_length=1, max_length=128)
    display_name: str | None = Field(default=None, max_length=160)

    @field_validator("patient_reference")
    @classmethod
    def validate_reference(cls, value: str) -> str:
        return _clean_required(value)

    @field_validator("display_name")
    @classmethod
    def normalize_display_name(cls, value: str | None) -> str | None:
        return value.strip() if value and value.strip() else None


class PatientUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_reference: str | None = Field(default=None, min_length=1, max_length=128)
    display_name: str | None = Field(default=None, max_length=160)

    @field_validator("patient_reference")
    @classmethod
    def validate_reference(cls, value: str | None) -> str | None:
        return _clean_required(value) if value is not None else None

    @field_validator("display_name")
    @classmethod
    def normalize_display_name(cls, value: str | None) -> str | None:
        return value.strip() if value and value.strip() else None


class PatientResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    patient_reference: str
    display_name: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class PatientListResponse(BaseModel):
    patients: list[PatientResponse]
    total: int
    limit: int
    offset: int
