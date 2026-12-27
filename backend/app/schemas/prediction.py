"""Public persisted benchmark prediction contracts."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.services.benchmark_inference_service import DISCLAIMER


PROBABILITY_NOTICE = "Model probabilities are experimental outputs, not validated clinical risk probabilities."
SHAP_NOTICE = "SHAP explains this benchmark model's behavior, not medical causation."


class CreatePredictionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PredictionEligibilityResponse(BaseModel):
    eligible: bool
    missing_features: list[str]
    invalid_features: list[str]
    reasons: list[str]
    disclaimer: str = DISCLAIMER


class PredictionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    clinical_record_id: str
    model_name: str
    model_version: str
    feature_schema_version: str
    prediction: str
    model_probabilities: dict[str, float]
    input_snapshot: dict
    validation_status: str
    created_at: datetime
    disclaimer: str = DISCLAIMER
    probability_notice: str = PROBABILITY_NOTICE


class PredictionListResponse(BaseModel):
    clinical_record_id: str
    predictions: list[PredictionResponse]


class ExplanationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    prediction_id: str
    class_order: list[str]
    feature_order: list[str]
    base_values: dict[str, float]
    shap_values: dict[str, dict[str, float]]
    contributions: dict
    created_at: datetime
    disclaimer: str = DISCLAIMER
    shap_notice: str = SHAP_NOTICE
