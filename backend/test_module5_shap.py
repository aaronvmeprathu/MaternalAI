import csv
import json

import joblib
import numpy as np
import pytest
from sklearn.ensemble import RandomForestClassifier
from sklearn.pipeline import Pipeline

from tools.maternal_risk_preprocessing import SAFE_FEATURES
from tools.maternal_risk_shap import ExplainabilityError, explain_batch, run_explainability
from tools.train_maternal_risk_baseline import load_partitioned_dataset


HEADERS = [
    "Patient ID", "Name", "Age", "Body Temperature(F) ", "Heart rate(bpm)",
    "Systolic Blood Pressure(mm Hg)", "Diastolic Blood Pressure(mm Hg)",
    "BMI(kg/m 2)", "Blood Glucose(HbA1c)",
    "Blood Glucose(Fasting hour-mg/dl)", "Status",
]


def write_fixture(source, assignments):
    rows = []
    split_rows = []
    labels = ["low risk", "mid risk", "high risk"] * 6
    for index, label in enumerate(labels, start=1):
        class_index = ["low risk", "mid risk", "high risk"].index(label)
        base = [20, 40, 60][class_index]
        row = {
            "Patient ID": str(index),
            "Name": f"Person {index}",
            "Age": str(base + index / 100),
            "Body Temperature(F) ": str(98.0 + class_index),
            "Heart rate(bpm)": str(70 + class_index * 20 + index / 100),
            "Systolic Blood Pressure(mm Hg)": str(120 + class_index * 20 + index / 100),
            "Diastolic Blood Pressure(mm Hg)": str(70 + class_index * 10 + index / 100),
            "BMI(kg/m 2)": str(22 + class_index + index / 100),
            "Blood Glucose(HbA1c)": str(40 + class_index * 5),
            "Blood Glucose(Fasting hour-mg/dl)": str(5.0 + class_index + index / 100),
            "Status": label,
        }
        rows.append(row)
        split = "train" if index <= 12 else "validation" if index <= 15 else "test"
        split_rows.append({"source_row": index + 1, "split": split, "target": label, "profile_group": f"group-{index}"})
    with source.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows(rows)
    with assignments.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["source_row", "split", "target", "profile_group"])
        writer.writeheader()
        writer.writerows(split_rows)


def make_model(source, assignments, model_path):
    partitions = load_partitioned_dataset(source, assignments)
    model = Pipeline([
        ("scaler", "passthrough"),
        ("model", RandomForestClassifier(n_estimators=25, random_state=42, n_jobs=1)),
    ])
    model.fit(partitions["train"].features, partitions["train"].targets)
    joblib.dump(model, model_path)
    return partitions


def test_shap_dimensions_class_mapping_reproducibility_and_consistency(tmp_path):
    source = tmp_path / "source.csv"
    assignments = tmp_path / "assignments.csv"
    model_path = tmp_path / "model.joblib"
    write_fixture(source, assignments)
    partitions = make_model(source, assignments, model_path)

    first = explain_batch(model_path, partitions["validation"].features)
    second = explain_batch(model_path, partitions["validation"].features)

    assert first.class_labels == ("low risk", "mid risk", "high risk")
    assert set(first.model_class_labels) == set(first.class_labels)
    assert first.features.shape == (3, len(SAFE_FEATURES))
    assert first.shap_values.shape == (3, len(SAFE_FEATURES), 3)
    assert first.base_values.shape == (3, 3)
    assert np.allclose(first.shap_values, second.shap_values)
    assert np.allclose(first.probabilities, second.probabilities)
    assert np.allclose(first.base_values + first.shap_values.sum(axis=1), first.probabilities, atol=1e-5)
    assert set(first.predictions) == {"low risk", "mid risk", "high risk"}


def test_shap_rejects_wrong_feature_dimensions(tmp_path):
    source = tmp_path / "source.csv"
    assignments = tmp_path / "assignments.csv"
    model_path = tmp_path / "model.joblib"
    write_fixture(source, assignments)
    make_model(source, assignments, model_path)
    with pytest.raises(ExplainabilityError, match="8 columns"):
        explain_batch(model_path, np.zeros((1, 7)))


def test_shap_saves_global_and_individual_explanations_without_identifiers(tmp_path):
    source = tmp_path / "source.csv"
    assignments = tmp_path / "assignments.csv"
    model_path = tmp_path / "model.joblib"
    output = tmp_path / "explanations"
    write_fixture(source, assignments)
    make_model(source, assignments, model_path)

    result = run_explainability(model_path, source, assignments, output)
    saved = json.loads((output / "shap_global_and_individual.json").read_text(encoding="utf-8"))

    assert result["additivity_verified"] is True
    assert len(result["individual_explanations"]) == 3
    assert {item["predicted_dataset_category"] for item in result["individual_explanations"]} == {"low risk", "mid risk", "high risk"}
    assert all(item["source_identifiers_included"] is False for item in saved["individual_explanations"])
    assert (output / "global_shap_bar.png").is_file()
    assert (output / "class_specific_shap_bar.png").is_file()
    assert (output / "high_risk_shap_beeswarm.png").is_file()
    assert all((output / f"waterfall_{label.replace(' ', '_')}.png").is_file() for label in ("low risk", "mid risk", "high risk"))
    assert "Patient ID" not in json.dumps(saved)
    assert "Name" not in json.dumps(saved)
