"""Read-only reliability audit for the saved Module 4 baseline model."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import joblib
import numpy as np
from sklearn.inspection import permutation_importance
from sklearn.metrics import accuracy_score, f1_score
from sklearn.tree import DecisionTreeClassifier, export_text

from .maternal_risk_preprocessing import SAFE_FEATURES
from .train_maternal_risk_baseline import (
    CLASSES,
    _evaluate,
    load_partitioned_dataset,
    verify_training_inputs,
)


def _combined_partition(partitions: dict) -> tuple[np.ndarray, np.ndarray]:
    features = np.vstack([partitions[split].features for split in ("train", "validation", "test")])
    targets = np.concatenate([np.asarray(partitions[split].targets) for split in ("train", "validation", "test")])
    return features, targets


def _feature_relationships(partitions: dict) -> dict:
    features, targets = _combined_partition(partitions)
    relationships = {}
    for index, feature in enumerate(SAFE_FEATURES):
        values = features[:, index]
        class_stats = {}
        for label in CLASSES:
            selected = values[targets == label]
            class_stats[label] = {
                "mean": float(np.mean(selected)),
                "std": float(np.std(selected)),
                "min": float(np.min(selected)),
                "max": float(np.max(selected)),
            }
        relationships[feature] = {
            "class_statistics": class_stats,
            "class_mean_range": float(max(item["mean"] for item in class_stats.values()) - min(item["mean"] for item in class_stats.values())),
        }
    return relationships


def _near_duplicate_report(partitions: dict) -> dict:
    vectors: dict[tuple[float, ...], list[str]] = defaultdict(list)
    exact_vectors: dict[tuple[float, ...], list[str]] = defaultdict(list)
    for split in ("train", "validation", "test"):
        for row in partitions[split].features:
            exact = tuple(float(value) for value in row)
            rounded = tuple(float(value) for value in np.round(row, 2))
            exact_vectors[exact].append(split)
            vectors[rounded].append(split)

    def cross_partition_groups(mapping: dict[tuple[float, ...], list[str]]) -> list[dict]:
        return [
            {"partitions": sorted(set(splits)), "count": len(splits)}
            for splits in mapping.values()
            if len(set(splits)) > 1
        ]

    return {
        "exact_canonical_profiles_cross_partition": cross_partition_groups(exact_vectors),
        "near_profiles_cross_partition_round_2_decimals": cross_partition_groups(vectors),
        "definition": "Near duplicate means all eight canonical numeric features match after rounding to two decimals.",
    }


def _importance_report(model, partitions: dict) -> dict:
    estimator = model.named_steps["model"]
    forest_importance = {
        feature: float(value)
        for feature, value in zip(SAFE_FEATURES, estimator.feature_importances_)
    }
    validation = partitions["validation"]
    permutation = permutation_importance(
        model,
        validation.features,
        validation.targets,
        scoring="f1_macro",
        n_repeats=10,
        random_state=42,
        n_jobs=1,
    )
    permutation_report = {
        feature: {
            "mean_f1_macro_decrease": float(mean),
            "std": float(std),
        }
        for feature, mean, std in zip(SAFE_FEATURES, permutation.importances_mean, permutation.importances_std)
    }
    return {
        "random_forest_impurity_importance": dict(sorted(forest_importance.items(), key=lambda item: item[1], reverse=True)),
        "validation_permutation_importance": dict(sorted(permutation_report.items(), key=lambda item: item[1]["mean_f1_macro_decrease"], reverse=True)),
    }


def _rule_surrogate(partitions: dict) -> dict:
    """Fit only a diagnostic shallow tree; never alter or replace the saved model."""
    tree = DecisionTreeClassifier(max_depth=4, random_state=42)
    tree.fit(partitions["train"].features, partitions["train"].targets)
    validation = partitions["validation"]
    prediction = tree.predict(validation.features)
    return {
        "purpose": "Diagnostic only; this shallow tree is not a replacement model and is not saved.",
        "max_depth": 4,
        "validation_accuracy": float(accuracy_score(validation.targets, prediction)),
        "validation_macro_f1": float(f1_score(validation.targets, prediction, labels=CLASSES, average="macro")),
        "tree_rules": export_text(tree, feature_names=list(SAFE_FEATURES)),
    }


def audit_model(model_path: Path, source: Path, split_assignments: Path, output_dir: Path) -> dict:
    """Audit a saved model without fitting or modifying it."""
    partitions = load_partitioned_dataset(source, split_assignments)
    verification = verify_training_inputs(source, split_assignments)
    model = joblib.load(model_path)
    reloaded_model = joblib.load(model_path)
    test = partitions["test"]
    original_predictions = model.predict(test.features)
    reloaded_predictions = reloaded_model.predict(test.features)
    original_probabilities = model.predict_proba(test.features)
    reloaded_probabilities = reloaded_model.predict_proba(test.features)

    evaluation = _evaluate(model, test)
    artifact_evaluation_path = model_path.parent / "evaluation_results.json"
    artifact_evaluation = json.loads(artifact_evaluation_path.read_text(encoding="utf-8")) if artifact_evaluation_path.exists() else {}
    selected_model = artifact_evaluation.get("selection", {}).get("selected_model")
    test_used_for_selection = bool(
        selected_model and set(artifact_evaluation.get("test", {})) != {selected_model}
    )
    report = {
        "model_path": str(model_path),
        "source_filename": source.name,
        "read_only": True,
        "model_modified": False,
        "pre_training_verification": verification,
        "saved_model_class": type(model.named_steps["model"]).__name__,
        "feature_order": list(SAFE_FEATURES),
        "feature_count": len(SAFE_FEATURES),
        "identifier_features": [],
        "target_leakage_features": [],
        "duplicate_audit": _near_duplicate_report(partitions),
        "label_generation_evidence": {
            "documentation": [
                "Local audit documentation describes Status as expert-assessed High/Mid/Low categories.",
                "The available documentation does not provide a reproducible threshold table or adjudication algorithm.",
                "The target is not a confirmed pregnancy complication outcome.",
            ],
            "diagnostic_shallow_tree": _rule_surrogate(partitions),
            "interpretation": "The near-perfect tree/forest performance and strong feature-label separation are consistent with labels generated from feature-derived rules or a highly structured synthetic process, but they do not prove the exact label-generation algorithm.",
        },
        "feature_relationships": _feature_relationships(partitions),
        "feature_importance": _importance_report(model, partitions),
        "evaluation_reproduction": {
            "test_metrics": evaluation,
            "class_order": list(CLASSES),
            "roc_auc_method": "One-vs-rest multiclass ROC-AUC, macro average, with probabilities aligned to sorted class labels.",
            "predictions_equal_after_reload": bool(np.array_equal(original_predictions, reloaded_predictions)),
            "probabilities_equal_after_reload": bool(np.allclose(original_probabilities, reloaded_probabilities)),
            "artifact_selected_model": selected_model,
            "test_used_for_model_selection": test_used_for_selection,
        },
        "reliability_conclusion": {
            "suitable_for_shap": True,
            "shap_scope": "Explain benchmark label reproduction only; do not present explanations as clinical causal factors.",
            "limitations": [
                "The source labels are not independently clinically validated.",
                "The source documentation does not disclose a reproducible label-generation rule.",
                "Near-perfect performance may reflect rule-based or synthetic label construction.",
                "No external, temporal, or site-held-out validation is available.",
            ],
        },
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "model_reliability_audit.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with (output_dir / "feature_importance.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["feature", "random_forest_impurity", "permutation_mean_f1_decrease", "permutation_std"])
        for feature in SAFE_FEATURES:
            writer.writerow([
                feature,
                report["feature_importance"]["random_forest_impurity_importance"][feature],
                report["feature_importance"]["validation_permutation_importance"][feature]["mean_f1_macro_decrease"],
                report["feature_importance"]["validation_permutation_importance"][feature]["std"],
            ])
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("split_assignments", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit_model(args.model, args.source, args.split_assignments, args.output_dir), indent=2))


if __name__ == "__main__":
    main()
