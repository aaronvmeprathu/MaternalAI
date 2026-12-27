"""Strict benchmark inference and SHAP service for the saved Module 4 model."""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Mapping

import joblib
import numpy as np

from app.services.maternal_risk_shap_service import explain_features


MODEL_FEATURES = (
    "age",
    "temperature",
    "pulse",
    "systolic_blood_pressure",
    "diastolic_blood_pressure",
    "bmi",
    "hba1c",
    "fasting_blood_glucose",
)
PROJECT_CLASSES = ("low risk", "mid risk", "high risk")
CANONICAL_UNITS = {
    "age": "years",
    "temperature": "°C",
    "pulse": "beats/min",
    "systolic_blood_pressure": "mmHg",
    "diastolic_blood_pressure": "mmHg",
    "bmi": "kg/m²",
    "hba1c": "%",
    "fasting_blood_glucose": "mg/dL",
}
MODEL_PATH_ENV = "MATERNALAI_MODEL_PATH"
DISCLAIMER = (
    "Experimental benchmark classification of existing dataset labels only; "
    "not a clinically validated diagnosis or prediction of a pregnancy complication."
)
UNIT_ALIASES = {
    "age": {"year", "years", "yr", "yrs"},
    "temperature": {"c", "°c", "celsius", "deg c"},
    "pulse": {"bpm", "beats/min", "beats per minute"},
    "systolic_blood_pressure": {"mmhg", "mm hg"},
    "diastolic_blood_pressure": {"mmhg", "mm hg"},
    "bmi": {"kg/m2", "kg/m²", "kg/m 2"},
    "hba1c": {"%", "percent"},
    "fasting_blood_glucose": {"mg/dl", "mg/dl ", "mg per dl"},
}
RANGES = {
    "age": (10.0, 60.0),
    "temperature": (35.0, 42.0),
    "pulse": (30.0, 220.0),
    "systolic_blood_pressure": (50.0, 250.0),
    "diastolic_blood_pressure": (30.0, 150.0),
    "bmi": (10.0, 80.0),
    "hba1c": (3.0, 20.0),
    "fasting_blood_glucose": (20.0, 600.0),
}


class BenchmarkInferenceError(ValueError):
    """Raised when benchmark input or model compatibility validation fails."""


class BenchmarkArtifactError(RuntimeError):
    """Raised when the configured model artifact is unavailable or incompatible."""


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL_PATH = PROJECT_ROOT / "models" / "maternal-risk-v1" / "random_forest.joblib"


def configured_model_path() -> Path:
    """Return the project-relative approved model path, or an explicit override.

    Relative overrides are anchored to the backend directory so behavior does
    not depend on the process working directory.
    """
    configured = os.getenv(MODEL_PATH_ENV)
    if not configured:
        return DEFAULT_MODEL_PATH
    path = Path(configured).expanduser()
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.resolve()


def load_compatible_model(model_path: Path | None = None):
    path = model_path or configured_model_path()
    if not path.is_file():
        raise BenchmarkArtifactError(f"Saved model artifact was not found: {path}")
    try:
        model = joblib.load(path)
    except Exception as exc:
        raise BenchmarkArtifactError("Saved model artifact could not be loaded.") from exc
    if not hasattr(model, "named_steps") or "model" not in model.named_steps:
        raise BenchmarkArtifactError("Saved model is not the expected sklearn Pipeline.")
    estimator = model.named_steps["model"]
    if type(estimator).__name__ != "RandomForestClassifier":
        raise BenchmarkArtifactError(f"Expected RandomForestClassifier, found {type(estimator).__name__}.")
    if estimator.n_features_in_ != len(MODEL_FEATURES):
        raise BenchmarkArtifactError("Saved model feature count does not match the canonical schema.")
    if set(str(label) for label in estimator.classes_) != set(PROJECT_CLASSES):
        raise BenchmarkArtifactError("Saved model classes do not match Low/Mid/High benchmark labels.")
    schema_path = path.parent / "feature_schema.json"
    if not schema_path.is_file():
        raise BenchmarkArtifactError("Saved model feature_schema.json is missing.")
    try:
        schema = __import__("json").loads(schema_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise BenchmarkArtifactError("Saved model feature schema could not be read.") from exc
    if schema.get("features") != list(MODEL_FEATURES):
        raise BenchmarkArtifactError("Saved model feature schema does not match the canonical order.")
    return model


def validate_canonical_features(features: Mapping[str, object], units: Mapping[str, object]) -> dict[str, float]:
    feature_keys = set(features)
    expected_keys = set(MODEL_FEATURES)
    if feature_keys != expected_keys:
        missing = sorted(expected_keys - feature_keys)
        unexpected = sorted(feature_keys - expected_keys)
        details = []
        if missing:
            details.append(f"missing features: {', '.join(missing)}")
        if unexpected:
            details.append(f"unexpected features: {', '.join(unexpected)}")
        raise BenchmarkInferenceError("Input must contain exactly the eight canonical features (" + "; ".join(details) + ").")
    if set(units) != expected_keys:
        raise BenchmarkInferenceError("Every canonical feature must have an explicit verified unit.")

    normalized: dict[str, float] = {}
    for feature in MODEL_FEATURES:
        unit = str(units[feature]).strip().lower()
        if unit not in UNIT_ALIASES[feature]:
            raise BenchmarkInferenceError(f"Ambiguous or unsupported unit for {feature}: {units[feature]!r}.")
        try:
            value = float(features[feature])
        except (TypeError, ValueError) as exc:
            raise BenchmarkInferenceError(f"{feature} must be numeric.") from exc
        if not math.isfinite(value):
            raise BenchmarkInferenceError(f"{feature} must be finite.")
        minimum, maximum = RANGES[feature]
        if not minimum <= value <= maximum:
            raise BenchmarkInferenceError(f"{feature} must be between {minimum:g} and {maximum:g} in its canonical unit.")
        normalized[feature] = value
    if normalized["systolic_blood_pressure"] <= normalized["diastolic_blood_pressure"]:
        raise BenchmarkInferenceError("Systolic blood pressure must be greater than diastolic blood pressure.")
    return normalized


def predict_benchmark(features: Mapping[str, object], units: Mapping[str, object], model_path: Path | None = None) -> dict:
    canonical = validate_canonical_features(features, units)
    model = load_compatible_model(model_path)
    matrix = np.asarray([[canonical[feature] for feature in MODEL_FEATURES]], dtype=float)
    model_classes = tuple(str(label) for label in model.named_steps["model"].classes_)
    probabilities_model_order = model.predict_proba(matrix)[0]
    class_indices = [model_classes.index(label) for label in PROJECT_CLASSES]
    probabilities = {
        label: float(probabilities_model_order[index])
        for label, index in zip(PROJECT_CLASSES, class_indices)
    }
    prediction = str(model.predict(matrix)[0])
    return {
        "success": True,
        "prediction": prediction,
        "model_probabilities": probabilities,
        "validation_status": "valid_canonical_input",
        "disclaimer": DISCLAIMER,
    }


def explain_benchmark(features: Mapping[str, object], units: Mapping[str, object], model_path: Path | None = None) -> dict:
    canonical = validate_canonical_features(features, units)
    path = model_path or configured_model_path()
    prediction = predict_benchmark(canonical, CANONICAL_UNITS, path)
    explanation = explain_features(path, np.asarray([[canonical[feature] for feature in MODEL_FEATURES]], dtype=float))
    if explanation["prediction"] != prediction["prediction"] or explanation["model_probabilities"] != prediction["model_probabilities"]:
        raise BenchmarkArtifactError("Prediction and SHAP explanation are not aligned.")
    return {
        **prediction,
        "feature_order": list(MODEL_FEATURES),
        "base_values": explanation["base_values"],
        "shap_values": explanation["shap_values"],
        "contributions_for_prediction": explanation["contributions_for_prediction"],
    }
