import csv
import json

import pytest

from tools.maternal_risk_splits import prepare_split_assignments


def write_source(path):
    headers = [
        "Patient ID", "Name", "Age", "Body Temperature(F) ", "Heart rate(bpm)",
        "Systolic Blood Pressure(mm Hg)", "Diastolic Blood Pressure(mm Hg)", "BMI(kg/m 2)", "Status",
    ]
    rows = [
        ["1", "A", "28", "98.6", "80", "120", "70", "24", "low risk"],
        ["2", "B", "28", "98.6", "80", "120", "70", "24", "low risk"],
        ["3", "C", "30", "98.6", "80", "120", "70", "25", "mid risk"],
        ["4", "D", "31", "98.6", "80", "120", "70", "26", "high risk"],
        ["5", "E", "101", "98.6", "80", "120", "70", "26", "high risk"],
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)


def test_split_assignments_keep_repeated_profiles_together(tmp_path):
    source = tmp_path / "source.csv"
    output = tmp_path / "splits"
    write_source(source)

    manifest = prepare_split_assignments(source, output, seed=42, validation_size=0.25, test_size=0.25)

    assert manifest["total_source_rows"] == 5
    assert manifest["excluded_rows"] == 1
    assert manifest["retained_rows"] == 4
    assert manifest["repeated_profile_group_count"] == 1
    assert manifest["training_ready"] is True
    rows = list(csv.DictReader((output / "split_assignments.csv").open(encoding="utf-8")))
    low_rows = [row for row in rows if row["target"] == "low risk"]
    assert len({row["split"] for row in low_rows}) == 1
    assert len({row["profile_group"] for row in low_rows}) == 1
    assert json.loads((output / "split_manifest.json").read_text())["excluded_rows"] == 1


def test_split_assignments_fail_on_conflicting_repeated_profile(tmp_path):
    source = tmp_path / "conflict.csv"
    output = tmp_path / "splits"
    write_source(source)
    rows = list(csv.DictReader(source.open(encoding="utf-8")))
    rows[1]["Status"] = "high risk"
    with source.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    with pytest.raises(ValueError, match="Conflicting target labels found for 1 clinical feature profile"):
        prepare_split_assignments(source, output)
    assert not output.exists()


def test_split_assignments_separate_integrity_exclusions_and_remain_deterministic(tmp_path):
    source = tmp_path / "integrity.csv"
    output_one = tmp_path / "splits-one"
    output_two = tmp_path / "splits-two"
    write_source(source)
    rows = list(csv.DictReader(source.open(encoding="utf-8")))
    rows[0]["Diastolic Blood Pressure(mm Hg)"] = "120"
    rows[2]["Systolic Blood Pressure(mm Hg)"] = "60"
    with source.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    first = prepare_split_assignments(source, output_one, seed=42, validation_size=0.25, test_size=0.25)
    second = prepare_split_assignments(source, output_two, seed=42, validation_size=0.25, test_size=0.25)

    assert first["published_excluded_rows"] == 1
    assert first["integrity_excluded_rows"] == 2
    assert first["retained_rows"] == 2
    assert first["split_counts"] == second["split_counts"]
    assert (output_one / "split_integrity_exclusions.csv").read_text(encoding="utf-8") == (output_two / "split_integrity_exclusions.csv").read_text(encoding="utf-8")

