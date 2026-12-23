import csv
import json

from tools.audit_maternal_risk import audit_csv


def write_source(path):
    headers = [
        "Patient ID", "Name", "Age", "Body Temperature(F) ", "Heart rate(bpm)",
        "Systolic Blood Pressure(mm Hg)", "Diastolic Blood Pressure(mm Hg)", "Status",
    ]
    rows = [
        ["1", "A", "28", "98.6", "80", "120", "70", "low risk"],
        ["2", "B", "101", "98.6", "80", "120", "70", "high risk"],
        ["3", "C", "30", "90", "80", "120", "70", "mid risk"],
        ["4", "D", "31", "98.6", "80", "120", "45", "mid risk"],
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)


def test_audit_creates_derived_outputs_without_modifying_source(tmp_path):
    source = tmp_path / "Mathernal_Risk.csv"
    output = tmp_path / "derived"
    write_source(source)
    original = source.read_bytes()
    report = audit_csv(source, output)

    assert source.read_bytes() == original
    assert report["row_count"] == 4
    assert report["excluded_row_count"] == 3
    assert report["retained_row_count"] == 1
    assert report["identifier_columns_excluded"] == ["Patient ID", "Name"]
    assert report["raw_target_counts"] == {"high risk": 1, "low risk": 1, "mid risk": 2}
    assert (output / "audit_report.json").exists()
    assert (output / "exclusions.csv").exists()
    assert (output / "cleaned_model_matrix.csv").exists()
    cleaned = (output / "cleaned_model_matrix.csv").read_text(encoding="utf-8")
    assert "Patient ID" not in cleaned
    assert "Name" not in cleaned
    assert json.loads((output / "audit_report.json").read_text())["source_modified"] is False


def test_audit_separates_invalid_bp_order_from_published_exclusions(tmp_path):
    source = tmp_path / "Mathernal_Risk.csv"
    output = tmp_path / "derived"
    headers = [
        "Patient ID", "Name", "Age", "Body Temperature(F) ", "Heart rate(bpm)",
        "Systolic Blood Pressure(mm Hg)", "Diastolic Blood Pressure(mm Hg)", "Status",
    ]
    rows = [
        ["1", "A", "28", "98.6", "80", "120", "120", "low risk"],
        ["2", "B", "29", "98.6", "80", "110", "120", "mid risk"],
        ["3", "C", "30", "98.6", "80", "120", "70", "high risk"],
    ]
    with source.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)
    original = source.read_bytes()

    report = audit_csv(source, output)

    assert source.read_bytes() == original
    assert report["published_excluded_row_count"] == 0
    assert report["integrity_excluded_row_count"] == 2
    assert report["integrity_exclusion_counts_by_rule"] == {
        "Systolic blood pressure less than or equal to diastolic blood pressure": 2
    }
    assert report["excluded_row_count"] == 2
    assert report["retained_row_count"] == 1
    integrity = list(csv.DictReader((output / "integrity_exclusions.csv").open(encoding="utf-8")))
    assert [row["reason_code"] for row in integrity] == ["INVALID_BP_ORDER", "INVALID_BP_ORDER"]
    assert "Patient ID" not in (output / "integrity_exclusions.csv").read_text(encoding="utf-8")

