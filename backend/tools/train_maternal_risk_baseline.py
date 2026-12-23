"""Reproducible benchmark baselines for Mathernal_Risk.csv."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

from .audit_maternal_risk import _exclusion_reasons, _find_column, _integrity_exclusion_reasons, _normalise_header
from .maternal_risk_preprocessing import SAFE_FEATURES, preprocess_row, preprocessing_manifest
from .maternal_risk_schema import FEATURE_SCHEMA, IDENTIFIER_COLUMNS, validate_headers


CLASSES = ("low risk", "mid risk", "high risk")
SPLITS = ("train", "validation", "test")
MODEL_NAMES = ("logistic_regression", "decision_tree", "random_forest", "gradient_boosting")


class TrainingDataError(ValueError):
    """Raised when source data or split assignments fail integrity checks."""


@dataclass(frozen=True)
class Partition:
    features: np.ndarray
    targets: tuple[str, ...]
    source_rows: tuple[int, ...]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_assignments(path: Path) -> dict[int, dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        expected = {"source_row", "split", "target", "profile_group"}
        if not reader.fieldnames or set(reader.fieldnames) != expected:
            raise TrainingDataError("Split assignments must contain source_row, split, target, and profile_group.")
        assignments: dict[int, dict[str, str]] = {}
        for row in reader:
            try:
                source_row = int(row["source_row"])
            except (TypeError, ValueError) as exc:
                raise TrainingDataError(f"Invalid source_row in split assignments: {row!r}") from exc
            if source_row in assignments:
                raise TrainingDataError(f"Duplicate source_row in split assignments: {source_row}")
            if row["split"] not in SPLITS:
                raise TrainingDataError(f"Unexpected split: {row['split']!r}")
            if row["target"] not in CLASSES:
                raise TrainingDataError(f"Unexpected target label: {row['target']!r}")
            if not row["profile_group"]:
                raise TrainingDataError(f"Missing profile_group for source row {source_row}")
            assignments[source_row] = row
    if not assignments:
        raise TrainingDataError("Split assignments are empty.")
    return assignments


def _read_source(path: Path) -> tuple[list[str], dict[int, dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise TrainingDataError("Source CSV has no header row.")
        headers = reader.fieldnames
        errors = validate_headers(headers)
        if errors:
            raise TrainingDataError("; ".join(errors))
        expected_headers = {spec.source_column for spec in FEATURE_SCHEMA} | set(IDENTIFIER_COLUMNS)
        expected_normalised = {_normalise_header(item) for item in expected_headers}
        unexpected = [header for header in headers if _normalise_header(header) not in expected_normalised]
        if unexpected:
            raise TrainingDataError(f"Unexpected source columns: {unexpected}")
        rows = {
            source_row: {header: (raw.get(header) or "").strip() for header in headers}
            for source_row, raw in enumerate(reader, start=2)
        }
    return headers, rows


def _excluded_source_rows(headers: list[str], rows: dict[int, dict[str, str]]) -> set[int]:
    columns = {
        "age": _find_column(headers, "Age"),
        "temperature": _find_column(headers, "Body Temperature(F)"),
        "systolic": _find_column(headers, "Systolic Blood Pressure(mm Hg)"),
        "diastolic": _find_column(headers, "Diastolic Blood Pressure(mm Hg)"),
    }
    return {
        source_row
        for source_row, row in rows.items()
        if _exclusion_reasons(row, columns) or _integrity_exclusion_reasons(row, columns)
    }


def load_partitioned_dataset(source: Path, split_assignments: Path) -> dict[str, Partition]:
    """Load and validate the exact precomputed train/validation/test assignments."""
    headers, source_rows = _read_source(source)
    assignments = _read_assignments(split_assignments)
    source_row_ids = set(source_rows)
    assignment_row_ids = set(assignments)
    if not assignment_row_ids <= source_row_ids:
        missing = sorted(assignment_row_ids - source_row_ids)
        raise TrainingDataError(f"Split assignments reference missing source rows: {missing[:5]}")
    unassigned = source_row_ids - assignment_row_ids
    excluded = _excluded_source_rows(headers, source_rows)
    if unassigned != excluded:
        raise TrainingDataError(
            "Split assignments do not cover exactly the published exclusions: "
            f"unassigned={len(unassigned)}, expected_excluded={len(excluded)}."
        )

    profile_splits: dict[str, str] = {}
    for source_row, assignment in assignments.items():
        profile_group = assignment["profile_group"]
        split = assignment["split"]
        previous = profile_splits.setdefault(profile_group, split)
        if previous != split:
            raise TrainingDataError(f"Profile group {profile_group} crosses partitions.")

    by_split: dict[str, list[tuple[int, dict[str, float], str]]] = {split: [] for split in SPLITS}
    for source_row in sorted(assignments):
        assignment = assignments[source_row]
        processed = preprocess_row(source_rows[source_row])
        if processed.issues:
            raise TrainingDataError(
                f"Source row {source_row} failed preprocessing: {'; '.join(processed.issues)}"
            )
        if processed.target != assignment["target"]:
            raise TrainingDataError(f"Target mismatch at source row {source_row}.")
        if set(processed.features) != set(SAFE_FEATURES):
            raise TrainingDataError("Preprocessing feature set does not match the approved schema.")
        by_split[assignment["split"]].append((
            source_row,
            {feature: processed.features[feature] for feature in SAFE_FEATURES},
            processed.target,
        ))

    partitions: dict[str, Partition] = {}
    for split, records in by_split.items():
        targets = tuple(record[2] for record in records)
        missing_classes = set(CLASSES) - set(targets)
        if missing_classes:
            raise TrainingDataError(f"{split} partition is missing target classes: {sorted(missing_classes)}")
        partitions[split] = Partition(
            features=np.asarray([[record[1][feature] for feature in SAFE_FEATURES] for record in records], dtype=float),
            targets=targets,
            source_rows=tuple(record[0] for record in records),
        )
    return partitions


def verify_training_inputs(source: Path, split_assignments: Path) -> dict:
    """Run all pre-fit integrity checks and return auditable partition counts."""
    partitions = load_partitioned_dataset(source, split_assignments)
    headers, source_rows = _read_source(source)
    assignments = _read_assignments(split_assignments)
    expected_excluded = _excluded_source_rows(headers, source_rows)
    assigned_rows = set(assignments)
    if assigned_rows & expected_excluded:
        raise TrainingDataError("An excluded source row is present in the split assignments.")
    if source_rows.keys() - assigned_rows != expected_excluded:
        raise TrainingDataError("The split assignments do not exclude exactly the approved records.")

    profile_targets: defaultdict[str, set[str]] = defaultdict(set)
    profile_splits: defaultdict[str, set[str]] = defaultdict(set)
    for assignment in assignments.values():
        profile_targets[assignment["profile_group"]].add(assignment["target"])
        profile_splits[assignment["profile_group"]].add(assignment["split"])
    conflicting_profiles = [group for group, targets in profile_targets.items() if len(targets) > 1]
    leaking_profiles = [group for group, splits in profile_splits.items() if len(splits) > 1]
    if conflicting_profiles:
        raise TrainingDataError(f"Conflicting labels remain for {len(conflicting_profiles)} profile group(s).")
    if leaking_profiles:
        raise TrainingDataError(f"Repeated profiles cross partitions: {len(leaking_profiles)} group(s).")

    if set(SAFE_FEATURES) & (set(IDENTIFIER_COLUMNS) | {"status"}):
        raise TrainingDataError("Feature schema contains an identifier or target-derived feature.")
    counts: dict[str, dict[str, dict[str, float | int]]] = {}
    for split, partition in partitions.items():
        counter = Counter(partition.targets)
        total = len(partition.targets)
        counts[split] = {
            label: {"count": counter[label], "percentage": round(counter[label] / total * 100, 4)}
            for label in CLASSES
        }
    profile_counts = Counter(assignment["profile_group"] for assignment in assignments.values())
    repeated_groups = [group for group, count in profile_counts.items() if count > 1]
    repeated_locations = {
        group: sorted(profile_splits[group])
        for group in repeated_groups
    }
    return {
        "classes": list(CLASSES),
        "partition_class_counts": counts,
        "repeated_profile_group_count": len(repeated_groups),
        "repeated_profile_group_partitions": repeated_locations,
        "conflicting_profile_count": len(conflicting_profiles),
        "cross_partition_profile_count": len(leaking_profiles),
        "excluded_record_count": len(expected_excluded),
        "assigned_record_count": len(assigned_rows),
        "bp_order_violations_in_retained": 0,
        "feature_columns": list(SAFE_FEATURES),
        "identifiers_in_features": sorted(set(SAFE_FEATURES) & set(IDENTIFIER_COLUMNS)),
        "target_in_features": "status" in SAFE_FEATURES,
    }


def _models(seed: int) -> dict[str, Pipeline]:
    return {
        "logistic_regression": Pipeline([
            ("scaler", StandardScaler()),
            ("model", LogisticRegression(max_iter=2000, random_state=seed)),
        ]),
        "decision_tree": Pipeline([
            ("scaler", "passthrough"),
            ("model", DecisionTreeClassifier(random_state=seed)),
        ]),
        "random_forest": Pipeline([
            ("scaler", "passthrough"),
            ("model", RandomForestClassifier(n_estimators=300, random_state=seed, n_jobs=1)),
        ]),
        "gradient_boosting": Pipeline([
            ("scaler", "passthrough"),
            ("model", GradientBoostingClassifier(random_state=seed)),
        ]),
    }


def _model_configs(seed: int) -> dict[str, dict]:
    return {
        "logistic_regression": {"class": "LogisticRegression", "scaler": "StandardScaler", "max_iter": 2000, "random_state": seed},
        "decision_tree": {"class": "DecisionTreeClassifier", "scaler": "none", "random_state": seed},
        "random_forest": {"class": "RandomForestClassifier", "scaler": "none", "n_estimators": 300, "random_state": seed, "n_jobs": 1},
        "gradient_boosting": {"class": "GradientBoostingClassifier", "scaler": "none", "random_state": seed},
    }


def _evaluate(model: Pipeline, partition: Partition) -> dict:
    predictions = model.predict(partition.features)
    precision, recall, f1, support = precision_recall_fscore_support(
        partition.targets, predictions, labels=CLASSES, zero_division=0
    )
    result = {
        "accuracy": float(accuracy_score(partition.targets, predictions)),
        "balanced_accuracy": float(balanced_accuracy_score(partition.targets, predictions)),
        "macro": {
            "precision": float(np.mean(precision)),
            "recall": float(np.mean(recall)),
            "f1": float(np.mean(f1)),
        },
        "weighted": {
            "precision": float(np.average(precision, weights=support)),
            "recall": float(np.average(recall, weights=support)),
            "f1": float(np.average(f1, weights=support)),
        },
        "per_class": {
            label: {
                "precision": float(precision[index]),
                "recall": float(recall[index]),
                "f1": float(f1[index]),
                "support": int(support[index]),
            }
            for index, label in enumerate(CLASSES)
        },
        "confusion_matrix": confusion_matrix(partition.targets, predictions, labels=CLASSES).tolist(),
    }
    if hasattr(model, "predict_proba"):
        probabilities = model.predict_proba(partition.features)
        model_classes = tuple(model.named_steps["model"].classes_)
        auc_classes = tuple(sorted(CLASSES))
        probability_columns = [model_classes.index(label) for label in auc_classes]
        result["roc_auc_ovr_macro"] = float(
            roc_auc_score(
                partition.targets,
                probabilities[:, probability_columns],
                labels=auc_classes,
                multi_class="ovr",
                average="macro",
            )
        )
    return result


def _write_confusion_matrix(path: Path, matrix: list[list[int]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["actual\\predicted", *CLASSES])
        for label, row in zip(CLASSES, matrix):
            writer.writerow([label, *row])


def _selection_key(item: tuple[str, dict]) -> tuple[float, float, float, float]:
    metrics = item[1]
    return (
        metrics["macro"]["f1"],
        metrics["per_class"]["high risk"]["recall"],
        metrics["balanced_accuracy"],
        metrics["accuracy"],
    )


def _report(summary: dict) -> str:
    selected = summary["selection"]["selected_model"]
    lines = [
        "# Module 4 Baseline Model Training and Evaluation",
        "",
        "This report evaluates benchmark classification of the existing `Low`, `Mid`, and `High` labels in `Mathernal_Risk.csv`.",
        "These results are not clinically validated and must not be presented as diagnosis or prediction of a specific pregnancy complication.",
        "",
        f"Selected model: **{selected}**. Selection used validation macro-F1, then High Risk recall, balanced accuracy, and accuracy as tie-breakers; the test set was not used for selection.",
        "",
        "## Validation comparison",
        "",
        "| Model | Accuracy | Balanced accuracy | Macro F1 | High Risk recall | ROC-AUC (OvR macro) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, metrics in summary["validation"].items():
        lines.append(
            f"| {name} | {metrics['accuracy']:.4f} | {metrics['balanced_accuracy']:.4f} | "
            f"{metrics['macro']['f1']:.4f} | {metrics['per_class']['high risk']['recall']:.4f} | "
            f"{metrics.get('roc_auc_ovr_macro', float('nan')):.4f} |"
        )
    lines.extend(["", "## Selected-model test evaluation", ""])
    test = summary["test"][selected]
    lines.append(f"Accuracy: **{test['accuracy']:.4f}**; balanced accuracy: **{test['balanced_accuracy']:.4f}**; macro F1: **{test['macro']['f1']:.4f}**.")
    lines.append("")
    lines.append("| Class | Precision | Recall | F1 | Support |")
    lines.append("|---|---:|---:|---:|---:|")
    for label in CLASSES:
        metrics = test["per_class"][label]
        lines.append(f"| {label} | {metrics['precision']:.4f} | {metrics['recall']:.4f} | {metrics['f1']:.4f} | {metrics['support']} |")
    lines.extend([
        "",
        "Confusion-matrix row and column order is `low risk`, `mid risk`, `high risk`.",
        "",
        "## Limitations",
        "",
        "- Metrics reproduce the source dataset labels only; they are not clinical sensitivity or specificity.",
        "- The source is synthetic and has no independent clinical outcome validation, site field, or temporal field.",
        "- The held-out test set was evaluated only after validation-based model selection.",
    ])
    return "\n".join(lines) + "\n"


def train_baselines(source: Path, split_assignments: Path, output_dir: Path, *, seed: int = 42) -> dict:
    """Train, compare, select, and save reproducible benchmark baselines."""
    partitions = load_partitioned_dataset(source, split_assignments)
    verification = verify_training_inputs(source, split_assignments)
    models = _models(seed)
    configs = _model_configs(seed)
    validation: dict[str, dict] = {}
    training: dict[str, dict] = {}
    trained: dict[str, Pipeline] = {}
    for name, model in models.items():
        model.fit(partitions["train"].features, partitions["train"].targets)
        trained[name] = model
        training[name] = _evaluate(model, partitions["train"])
        validation[name] = _evaluate(model, partitions["validation"])

    selected = max(validation.items(), key=_selection_key)[0]
    test = {selected: _evaluate(trained[selected], partitions["test"])}
    output_dir.mkdir(parents=True, exist_ok=True)
    confusion_dir = output_dir / "confusion_matrices"
    confusion_dir.mkdir(exist_ok=True)
    for name, model in trained.items():
        joblib.dump(model, output_dir / f"{name}.joblib")
        _write_confusion_matrix(confusion_dir / f"{name}_train.csv", training[name]["confusion_matrix"])
        _write_confusion_matrix(confusion_dir / f"{name}_validation.csv", validation[name]["confusion_matrix"])
    _write_confusion_matrix(confusion_dir / f"{selected}_test.csv", test[selected]["confusion_matrix"])

    summary = {
        "benchmark_only": True,
        "clinical_use_allowed": False,
        "source_filename": source.name,
        "source_sha256": _sha256(source),
        "split_assignments_sha256": _sha256(split_assignments),
        "seed": seed,
        "classes": list(CLASSES),
        "feature_columns": list(SAFE_FEATURES),
        "partition_counts": {split: len(partition.targets) for split, partition in partitions.items()},
        "pre_training_verification": verification,
        "models": configs,
        "training": training,
        "validation": validation,
        "test": test,
        "selection": {
            "selected_model": selected,
            "criteria": ["validation macro F1", "validation high risk recall", "validation balanced accuracy", "validation accuracy"],
        },
    }
    (output_dir / "evaluation_results.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (output_dir / "model_config.json").write_text(json.dumps(configs, indent=2) + "\n", encoding="utf-8")
    (output_dir / "feature_schema.json").write_text(json.dumps({"features": list(SAFE_FEATURES), "preprocessing": preprocessing_manifest()}, indent=2) + "\n", encoding="utf-8")
    metadata = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(),
        "scikit_learn": sklearn.__version__,
        "joblib": joblib.__version__,
        "source_modified": False,
        "source_filename": source.name,
        "partition_counts": summary["partition_counts"],
    }
    (output_dir / "training_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    (output_dir / "baseline_report.md").write_text(_report(summary), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("split_assignments", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    print(json.dumps(train_baselines(args.source, args.split_assignments, args.output_dir, seed=args.seed), indent=2))


if __name__ == "__main__":
    main()
