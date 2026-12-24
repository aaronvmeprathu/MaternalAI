from pydantic import BaseModel, ConfigDict, Field


class BenchmarkPredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    features: dict[str, float] = Field(description="Exactly the eight canonical normalized model features.")
    units: dict[str, str] = Field(description="Explicit canonical units for every feature.")


class BenchmarkPredictResponse(BaseModel):
    success: bool
    prediction: str
    model_probabilities: dict[str, float]
    validation_status: str
    disclaimer: str


class BenchmarkExplainResponse(BenchmarkPredictResponse):
    feature_order: list[str]
    base_values: dict[str, float]
    shap_values: dict[str, dict[str, float]]
    contributions_for_prediction: dict[str, list[dict[str, float | str]]]
