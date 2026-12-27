import json

import joblib
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sklearn.ensemble import RandomForestClassifier
from sklearn.pipeline import Pipeline

from main import app
from app.services.benchmark_inference_service import (
    BenchmarkInferenceError,
    MODEL_FEATURES,
    predict_benchmark,
    configured_model_path,
    DEFAULT_MODEL_PATH,
)
from app.services.clinical_review_service import apply_human_correction, create_review_state


def units():
    return {
        "age": "years",
        "temperature": "°C",
        "pulse": "beats/min",
        "systolic_blood_pressure": "mmHg",
        "diastolic_blood_pressure": "mmHg",
        "bmi": "kg/m²",
        "hba1c": "%",
        "fasting_blood_glucose": "mg/dL",
    }


def features():
    return {
        "age": 28.0,
        "temperature": 37.0,
        "pulse": 80.0,
        "systolic_blood_pressure": 120.0,
        "diastolic_blood_pressure": 70.0,
        "bmi": 24.0,
        "hba1c": 5.9,
        "fasting_blood_glucose": 104.4,
    }


def write_model(tmp_path):
    x = np.asarray([
        [20, 36.5, 70, 110, 70, 21, 5.2, 90],
        [30, 37.0, 80, 120, 75, 24, 5.8, 105],
        [40, 38.0, 110, 160, 100, 28, 7.0, 150],
        [22, 36.6, 72, 112, 72, 22, 5.3, 92],
        [32, 37.1, 82, 122, 77, 25, 5.9, 108],
        [42, 38.1, 115, 165, 105, 29, 7.2, 160],
    ], dtype=float)
    y = np.asarray(["low risk", "mid risk", "high risk", "low risk", "mid risk", "high risk"])
    model = Pipeline([
        ("scaler", "passthrough"),
        ("model", RandomForestClassifier(n_estimators=20, random_state=42, n_jobs=1)),
    ])
    model.fit(x, y)
    path = tmp_path / "random_forest.joblib"
    joblib.dump(model, path)
    (tmp_path / "feature_schema.json").write_text(json.dumps({"features": list(MODEL_FEATURES)}), encoding="utf-8")
    return path



def test_default_model_path_is_project_relative_and_independent_of_cwd(tmp_path, monkeypatch):
    monkeypatch.delenv("MATERNALAI_MODEL_PATH", raising=False)
    monkeypatch.chdir(tmp_path)

    assert configured_model_path() == DEFAULT_MODEL_PATH
    assert DEFAULT_MODEL_PATH.parts[-3:] == ("models", "maternal-risk-v1", "random_forest.joblib")


def test_relative_model_override_is_anchored_to_backend(monkeypatch):
    monkeypatch.setenv("MATERNALAI_MODEL_PATH", "models/custom/random_forest.joblib")

    assert configured_model_path().is_absolute()
    assert configured_model_path().as_posix().endswith("/backend/models/custom/random_forest.joblib")

def test_valid_prediction_and_reversed_input_order(tmp_path):
    model_path = write_model(tmp_path)
    reversed_features = dict(reversed(list(features().items())))

    result = predict_benchmark(reversed_features, units(), model_path)

    assert result["validation_status"] == "valid_canonical_input"
    assert set(result["model_probabilities"]) == {"low risk", "mid risk", "high risk"}
    assert sum(result["model_probabilities"].values()) == pytest.approx(1.0)
    assert "clinically validated" in result["disclaimer"]


@pytest.mark.parametrize("bad_features", [
    {key: value for key, value in features().items() if key != "bmi"},
    {key: value for key, value in features().items() if key != "hba1c"},
    {**features(), "unexpected": 1.0},
    {**features(), "Patient ID": 123.0},
])
def test_rejects_missing_or_unexpected_features(tmp_path, bad_features):
    model_path = write_model(tmp_path)
    with pytest.raises(BenchmarkInferenceError):
        predict_benchmark(bad_features, units(), model_path)


def test_rejects_ambiguous_units_invalid_bp_non_numeric_and_non_finite(tmp_path):
    model_path = write_model(tmp_path)
    ambiguous = units()
    ambiguous["fasting_blood_glucose"] = "mmol/L"
    with pytest.raises(BenchmarkInferenceError, match="Ambiguous"):
        predict_benchmark(features(), ambiguous, model_path)
    invalid_bp = {**features(), "systolic_blood_pressure": 70.0, "diastolic_blood_pressure": 70.0}
    with pytest.raises(BenchmarkInferenceError, match="Systolic"):
        predict_benchmark(invalid_bp, units(), model_path)
    non_numeric = {**features(), "bmi": "not-a-number"}
    with pytest.raises(BenchmarkInferenceError, match="numeric"):
        predict_benchmark(non_numeric, units(), model_path)
    non_finite = {**features(), "bmi": float("inf")}
    with pytest.raises(BenchmarkInferenceError, match="finite"):
        predict_benchmark(non_finite, units(), model_path)


def test_prediction_and_shap_endpoint_are_consistent(tmp_path, monkeypatch):
    model_path = write_model(tmp_path)
    monkeypatch.setenv("MATERNALAI_MODEL_PATH", str(model_path))
    with TestClient(app) as client:
        prediction = client.post("/api/benchmark/predict", json={"features": features(), "units": units()})
        explanation = client.post("/api/benchmark/explain", json={"features": features(), "units": units()})
    assert prediction.status_code == 200
    assert explanation.status_code == 200
    assert prediction.json()["prediction"] == explanation.json()["prediction"]
    assert set(explanation.json()["shap_values"]) == {"low risk", "mid risk", "high risk"}
    assert explanation.json()["feature_order"] == list(MODEL_FEATURES)


def test_review_state_preserves_original_and_correction_history():
    state = create_review_state({
        "key": "bmi",
        "label": "BMI",
        "value": "24",
        "original_value": "24",
        "unit": "kg/m²",
        "source_text": "BMI 24 kg/m²",
    })
    corrected = apply_human_correction(state, "25", "kg/m²", "Human reviewer corrected OCR transcription")
    assert corrected["original"] == {"value": "24", "unit": "kg/m²"}
    assert corrected["reviewed"] == {"value": "25", "unit": "kg/m²"}
    assert len(corrected["correction_history"]) == 1
    assert corrected["canonical"] is None
