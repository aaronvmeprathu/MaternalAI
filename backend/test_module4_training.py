import csv
import json

import joblib
import pytest

from tools.maternal_risk_preprocessing import SAFE_FEATURES
from tools.train_maternal_risk_baseline import (
    TrainingDataError,
    load_partitioned_dataset,
    train_baselines,
    verify_training_inputs,
)


HEADERS = [
    "Patient ID", "Name", "Age", "Body Temperature(F) ", "Heart rate(bpm)",
    "Systolic Blood Pressure(mm Hg)", "Diastolic Blood Pressure(mm Hg)",
    "BMI(kg/m 2)", "Blood Glucose(HbA1c)",
    "Blood Glucose(Fasting hour-mg/dl)", "Status",
]


def write_fixture(source, assignments, extra_header=None):
    headers = HEADERS + ([extra_header] if extra_header else [])
    rows = []
    split_rows = []
    labels = ["low risk", "mid risk", "high risk"] * 6
    for index, label in enumerate(labels, start=1):
        row = {
            "Patient ID": str(index),
            "Name": f"Person {index}",
            "Age": str(25 + index),
            "Body Temperature(F) ": "98.6",
            "Heart rate(bpm)": str(70 + index),
            "Systolic Blood Pressure(mm Hg)": str(115 + index),
            "Diastolic Blood Pressure(mm Hg)": "70",
            "BMI(kg/m 2)": "23.5",
            "Blood Glucose(HbA1c)": "42",
            "Blood Glucose(Fasting hour-mg/dl)": "5.2",
            "Status": label,
        }
        if extra_header:
            row[extra_header] = "unexpected"
        rows.append(row)
        split = "train" if index <= 12 else "validation" if index <= 15 else "test"
        split_rows.append({
            "source_row": index + 1,
            "split": split,
            "target": label,
            "profile_group": f"group-{index}",
        })
    with source.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
    with assignments.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["source_row", "split", "target", "profile_group"])
        writer.writeheader()
        writer.writerows(split_rows)


def test_training_execution_prediction_output_and_artifacts(tmp_path):
    source = tmp_path / "source.csv"
    assignments = tmp_path / "assignments.csv"
    output = tmp_path / "artifacts"
    write_fixture(source, assignments)

    summary = train_baselines(source, assignments, output)

    assert set(summary["models"]) == {"logistic_regression", "decision_tree", "random_forest", "gradient_boosting"}
    assert summary["partition_counts"] == {"train": 12, "validation": 3, "test": 3}
    assert summary["pre_training_verification"]["conflicting_profile_count"] == 0
    assert summary["pre_training_verification"]["cross_partition_profile_count"] == 0
    assert summary["selection"]["selected_model"] in summary["models"]
    assert set(summary["test"]) == {summary["selection"]["selected_model"]}
    for model_name in summary["models"]:
        model = joblib.load(output / f"{model_name}.joblib")
        partitions = load_partitioned_dataset(source, assignments)
        predictions = model.predict(partitions["validation"].features)
        assert set(predictions) <= {"low risk", "mid risk", "high risk"}
        assert len(predictions) == 3
    assert set(json.loads((output / "feature_schema.json").read_text())["features"]) == set(SAFE_FEATURES)
    assert (output / "baseline_report.md").is_file()


def test_training_is_reproducible(tmp_path):
    source = tmp_path / "source.csv"
    assignments = tmp_path / "assignments.csv"
    write_fixture(source, assignments)
    first = train_baselines(source, assignments, tmp_path / "first")
    second = train_baselines(source, assignments, tmp_path / "second")
    assert first["validation"] == second["validation"]
    assert first["selection"] == second["selection"]


def test_training_rejects_unexpected_features(tmp_path):
    source = tmp_path / "source.csv"
    assignments = tmp_path / "assignments.csv"
    write_fixture(source, assignments, extra_header="Unexpected Feature")
    with pytest.raises(TrainingDataError, match="Unexpected source columns"):
        load_partitioned_dataset(source, assignments)


def test_training_rejects_profile_leakage_across_partitions(tmp_path):
    source = tmp_path / "source.csv"
    assignments = tmp_path / "assignments.csv"
    write_fixture(source, assignments)
    rows = list(csv.DictReader(assignments.open(encoding="utf-8")))
    rows[1]["profile_group"] = rows[0]["profile_group"]
    rows[1]["split"] = "validation"
    with assignments.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(TrainingDataError, match="crosses partitions"):
        load_partitioned_dataset(source, assignments)


def test_pre_training_verification_reports_class_counts_and_feature_safety(tmp_path):
    source = tmp_path / "source.csv"
    assignments = tmp_path / "assignments.csv"
    write_fixture(source, assignments)

    verification = verify_training_inputs(source, assignments)

    assert verification["classes"] == ["low risk", "mid risk", "high risk"]
    assert verification["partition_class_counts"]["train"]["low risk"]["count"] == 4
    assert verification["partition_class_counts"]["validation"]["high risk"]["count"] == 1
    assert verification["partition_class_counts"]["test"]["mid risk"]["count"] == 1
    assert verification["identifiers_in_features"] == []
    assert verification["target_in_features"] is False
    assert verification["bp_order_violations_in_retained"] == 0
