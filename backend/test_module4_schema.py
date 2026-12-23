import pytest

from tools.maternal_risk_schema import (
    SchemaBlockedError,
    blocked_features,
    prepare_model_row,
    validate_headers,
)


HEADERS = [
    "Patient ID", "Name", "Age", "Body Temperature(F)", "Heart rate(bpm)",
    "Systolic Blood Pressure(mm Hg)", "Diastolic Blood Pressure(mm Hg)",
    "BMI(kg/m 2)", "Blood Glucose(HbA1c)",
    "Blood Glucose(Fasting hour-mg/dl)", "Status",
]


def test_schema_requires_all_source_columns():
    assert validate_headers(HEADERS[:-1]) == ["Missing required column: Status"]


def test_confirmed_india_units_are_model_allowed():
    assert blocked_features() == []
    row = {header: "1" for header in HEADERS}
    prepared = prepare_model_row(row)
    assert prepared["hba1c"] == "1"
    assert prepared["fasting_blood_glucose"] == "1"


def test_schema_can_prepare_explicit_review_rows_without_identifiers_or_target():
    row = {header: "1" for header in HEADERS}
    prepared = prepare_model_row(row, include_unresolved=True)
    assert "Patient ID" not in prepared
    assert "Name" not in prepared
    assert "status" not in prepared
    assert prepared["systolic_blood_pressure"] == "1"

