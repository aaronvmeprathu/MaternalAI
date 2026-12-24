"""Isolated SHAP explainability for the saved Module 4 Random Forest."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import joblib
import matplotlib
import numpy as np
import shap
from sklearn.ensemble import RandomForestClassifier

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from .maternal_risk_preprocessing import SAFE_FEATURES
from .train_maternal_risk_baseline import load_partitioned_dataset


PROJECT_CLASSES = ("low risk", "mid risk", "high risk")


class ExplainabilityError(ValueError):
    """Raised when the saved model or SHAP output is incompatible."""


@dataclass(frozen=True)
class ExplanationBatch:
    features: np.ndarray
    predictions: tuple[str, ...]
    probabilities: np.ndarray
    shap_values: np.ndarray
    base_values: np.ndarray
    class_labels: tuple[str, ...]
    model_class_labels: tuple[str, ...]


def _load_model(model_path: Path):
    model = joblib.load(model_path)
    if not hasattr(model, "named_steps") or "model" not in model.named_steps:
        raise ExplainabilityError("Saved artifact is not the expected sklearn Pipeline.")
    estimator = model.named_steps["model"]
    if not isinstance(estimator, RandomForestClassifier):
        raise ExplainabilityError(f"Expected RandomForestClassifier, found {type(estimator).__name__}.")
    model_classes = tuple(str(label) for label in estimator.classes_)
    if set(model_classes) != set(PROJECT_CLASSES):
        raise ExplainabilityError(f"Model classes do not match project classes: {model_classes}")
    if estimator.n_features_in_ != len(SAFE_FEATURES):
        raise ExplainabilityError(f"Expected {len(SAFE_FEATURES)} model features, found {estimator.n_features_in_}.")
    return model, estimator, model_classes


def _normalise_values(values, samples: int, features: int, classes: int) -> np.ndarray:
    if isinstance(values, list):
        array = np.stack([np.asarray(value) for value in values], axis=-1)
    else:
        array = np.asarray(values)
    if array.ndim == 2:
        if classes == 1:
            array = array[:, :, None]
        elif samples == 1 and array.shape == (features, classes):
            array = array[None, :, :]
        else:
            raise ExplainabilityError(f"Ambiguous SHAP values shape: {array.shape}")
    if array.ndim != 3:
        raise ExplainabilityError(f"Expected 3D SHAP values, found shape {array.shape}")
    expected = (samples, features, classes)
    if array.shape == expected:
        return array
    if array.shape == (classes, samples, features):
        return np.transpose(array, (1, 2, 0))
    if array.shape == (samples, classes, features):
        return np.transpose(array, (0, 2, 1))
    raise ExplainabilityError(f"Unsupported SHAP values shape {array.shape}; expected a permutation of {expected}")


def _normalise_base_values(values, samples: int, classes: int) -> np.ndarray:
    array = np.asarray(values)
    if array.ndim == 0:
        return np.full((samples, classes), float(array))
    if array.ndim == 1:
        if array.size == classes:
            return np.tile(array, (samples, 1))
        if array.size == samples and classes == 1:
            return array[:, None]
    if array.shape == (samples, classes):
        return array
    if array.shape == (classes, samples):
        return array.T
    raise ExplainabilityError(f"Unsupported SHAP base_values shape {array.shape}")


def explain_batch(model_path: Path, features: np.ndarray) -> ExplanationBatch:
    """Explain a batch while explicitly mapping model classes to project order."""
    model, estimator, model_class_labels = _load_model(model_path)
    matrix = np.asarray(features, dtype=float)
    if matrix.ndim == 1:
        matrix = matrix[None, :]
    if matrix.ndim != 2 or matrix.shape[1] != len(SAFE_FEATURES):
        raise ExplainabilityError(f"Expected feature matrix with {len(SAFE_FEATURES)} columns, found {matrix.shape}")
    predictions = tuple(str(label) for label in model.predict(matrix))
    probabilities_model_order = np.asarray(model.predict_proba(matrix), dtype=float)
    class_indices = [model_class_labels.index(label) for label in PROJECT_CLASSES]
    probabilities = probabilities_model_order[:, class_indices]
    explainer = shap.TreeExplainer(estimator)
    explanation = explainer(matrix)
    values_model_order = _normalise_values(explanation.values, len(matrix), len(SAFE_FEATURES), len(model_class_labels))
    base_model_order = _normalise_base_values(explanation.base_values, len(matrix), len(model_class_labels))
    shap_values = values_model_order[:, :, class_indices]
    base_values = base_model_order[:, class_indices]
    if not np.allclose(base_values + shap_values.sum(axis=1), probabilities, atol=1e-5):
        raise ExplainabilityError("SHAP additivity check failed against model probabilities.")
    return ExplanationBatch(
        features=matrix,
        predictions=predictions,
        probabilities=probabilities,
        shap_values=shap_values,
        base_values=base_values,
        class_labels=PROJECT_CLASSES,
        model_class_labels=model_class_labels,
    )


def _top_contributions(batch: ExplanationBatch, index: int, class_index: int, limit: int = 3) -> dict:
    values = batch.shap_values[index, :, class_index]
    entries = [
        {"feature": feature, "value": float(values[position])}
        for position, feature in enumerate(SAFE_FEATURES)
    ]
    positive = sorted((entry for entry in entries if entry["value"] > 0), key=lambda item: item["value"], reverse=True)[:limit]
    negative = sorted((entry for entry in entries if entry["value"] < 0), key=lambda item: item["value"])[:limit]
    return {"toward_class": positive, "away_from_class": negative}


def _individual_records(batch: ExplanationBatch, indices_by_class: dict[str, int]) -> list[dict]:
    records = []
    for label in PROJECT_CLASSES:
        index = indices_by_class[label]
        predicted_index = PROJECT_CLASSES.index(batch.predictions[index])
        records.append({
            "record_index": index,
            "source_identifiers_included": False,
            "predicted_dataset_category": batch.predictions[index],
            "model_probabilities": {
                class_label: float(batch.probabilities[index, class_index])
                for class_index, class_label in enumerate(PROJECT_CLASSES)
            },
            "features": {
                feature: float(batch.features[index, feature_index])
                for feature_index, feature in enumerate(SAFE_FEATURES)
            },
            "base_values": {
                class_label: float(batch.base_values[index, class_index])
                for class_index, class_label in enumerate(PROJECT_CLASSES)
            },
            "shap_values": {
                class_label: {
                    feature: float(batch.shap_values[index, feature_index, class_index])
                    for feature_index, feature in enumerate(SAFE_FEATURES)
                }
                for class_index, class_label in enumerate(PROJECT_CLASSES)
            },
            "contributions_for_predicted_class": _top_contributions(batch, index, predicted_index),
        })
    return records


def _save_plots(batch: ExplanationBatch, output_dir: Path) -> None:
    values = batch.shap_values
    mean_abs_by_class = np.mean(np.abs(values), axis=0)
    mean_abs_global = np.mean(mean_abs_by_class, axis=1)
    order = np.argsort(mean_abs_global)
    fig, ax = plt.subplots(figsize=(9, 5))
    ax.barh([SAFE_FEATURES[index] for index in order], mean_abs_global[order], color="#4c78a8")
    ax.set_xlabel("Mean absolute SHAP value")
    ax.set_title("Global SHAP feature importance")
    fig.tight_layout()
    fig.savefig(output_dir / "global_shap_bar.png", dpi=160)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 5))
    width = 0.25
    positions = np.arange(len(SAFE_FEATURES))
    for class_index, label in enumerate(PROJECT_CLASSES):
        ax.bar(positions + (class_index - 1) * width, mean_abs_by_class[:, class_index], width, label=label)
    ax.set_xticks(positions, SAFE_FEATURES, rotation=35, ha="right")
    ax.set_ylabel("Mean absolute SHAP value")
    ax.set_title("Class-specific SHAP importance")
    ax.legend()
    fig.tight_layout()
    fig.savefig(output_dir / "class_specific_shap_bar.png", dpi=160)
    plt.close(fig)

    high_index = PROJECT_CLASSES.index("high risk")
    high_explanation = shap.Explanation(
        values=values[:, :, high_index],
        base_values=batch.base_values[:, high_index],
        data=batch.features,
        feature_names=list(SAFE_FEATURES),
    )
    shap.plots.beeswarm(high_explanation, max_display=len(SAFE_FEATURES), show=False)
    plt.gcf().tight_layout()
    plt.gcf().savefig(output_dir / "high_risk_shap_beeswarm.png", dpi=160, bbox_inches="tight")
    plt.close(plt.gcf())


def _save_waterfalls(batch: ExplanationBatch, records: list[dict], output_dir: Path) -> None:
    for record in records:
        index = record["record_index"]
        predicted_class = record["predicted_dataset_category"]
        class_index = PROJECT_CLASSES.index(predicted_class)
        explanation = shap.Explanation(
            values=batch.shap_values[index, :, class_index],
            base_values=batch.base_values[index, class_index],
            data=batch.features[index],
            feature_names=list(SAFE_FEATURES),
        )
        shap.plots.waterfall(explanation, max_display=len(SAFE_FEATURES), show=False)
        plt.gcf().tight_layout()
        plt.gcf().savefig(output_dir / f"waterfall_{predicted_class.replace(' ', '_')}.png", dpi=160, bbox_inches="tight")
        plt.close(plt.gcf())


def run_explainability(model_path: Path, source: Path, split_assignments: Path, output_dir: Path) -> dict:
    """Generate global and one-per-class local explanations from validation rows."""
    partitions = load_partitioned_dataset(source, split_assignments)
    validation = partitions["validation"]
    batch = explain_batch(model_path, validation.features)
    indices_by_class = {}
    for label in PROJECT_CLASSES:
        matches = [index for index, prediction in enumerate(batch.predictions) if prediction == label]
        if not matches:
            raise ExplainabilityError(f"No validation prediction available for class {label}.")
        indices_by_class[label] = matches[0]
    records = _individual_records(batch, indices_by_class)
    output_dir.mkdir(parents=True, exist_ok=True)
    _save_plots(batch, output_dir)
    _save_waterfalls(batch, records, output_dir)
    mean_abs_by_class = np.mean(np.abs(batch.shap_values), axis=0)
    result = {
        "benchmark_only": True,
        "clinical_use_allowed": False,
        "model_path": str(model_path),
        "explanation_partition": "validation",
        "shap_version": shap.__version__,
        "feature_order": list(SAFE_FEATURES),
        "model_class_order": list(batch.model_class_labels),
        "project_class_order": list(PROJECT_CLASSES),
        "shap_values_shape": list(batch.shap_values.shape),
        "base_values_shape": list(batch.base_values.shape),
        "additivity_verified": True,
        "global_mean_absolute_shap": {
            feature: float(np.mean(mean_abs_by_class[feature_index]))
            for feature_index, feature in enumerate(SAFE_FEATURES)
        },
        "class_mean_absolute_shap": {
            class_label: {
                feature: float(mean_abs_by_class[feature_index, class_index])
                for feature_index, feature in enumerate(SAFE_FEATURES)
            }
            for class_index, class_label in enumerate(PROJECT_CLASSES)
        },
        "individual_explanations": records,
        "limitations": [
            "SHAP values explain model behavior for reproducing existing dataset labels.",
            "SHAP values are not causal clinical factors or medical recommendations.",
        ],
    }
    (output_dir / "shap_global_and_individual.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("split_assignments", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(run_explainability(args.model, args.source, args.split_assignments, args.output_dir), indent=2))


if __name__ == "__main__":
    main()
