"""Small adapter around the existing Module 5 SHAP implementation."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from tools.maternal_risk_shap import explain_batch
from tools.maternal_risk_preprocessing import SAFE_FEATURES


def explain_features(model_path: Path, features: np.ndarray) -> dict:
    batch = explain_batch(model_path, features)
    index = 0
    predicted = batch.predictions[index]
    predicted_index = batch.class_labels.index(predicted)
    predicted_values = batch.shap_values[index, :, predicted_index]
    entries = [
        {"feature": feature, "value": float(predicted_values[feature_index])}
        for feature_index, feature in enumerate(SAFE_FEATURES)
    ]
    toward = sorted((entry for entry in entries if entry["value"] > 0), key=lambda item: item["value"], reverse=True)
    away = sorted((entry for entry in entries if entry["value"] < 0), key=lambda item: item["value"])
    return {
        "prediction": predicted,
        "model_probabilities": {
            label: float(batch.probabilities[index, class_index])
            for class_index, label in enumerate(batch.class_labels)
        },
        "base_values": {
            label: float(batch.base_values[index, class_index])
            for class_index, label in enumerate(batch.class_labels)
        },
        "shap_values": {
            label: {
                feature: float(batch.shap_values[index, feature_index, class_index])
                for feature_index, feature in enumerate(SAFE_FEATURES)
            }
            for class_index, label in enumerate(batch.class_labels)
        },
        "contributions_for_prediction": {
            "toward_class": toward[:3],
            "away_from_class": away[:3],
        },
    }
