"""Formal Module 4 schema and unit policy for the Bangladesh risk dataset."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


class SchemaBlockedError(ValueError):
    """Raised when an unresolved feature is used for model input."""


@dataclass(frozen=True)
class FeatureSpec:
    source_column: str
    canonical_key: str
    role: str
    canonical_unit: str | None
    source_unit_status: str
    model_allowed: bool
    notes: str


FEATURE_SCHEMA = (
    FeatureSpec("Age", "age", "feature", "years", "verified", True, "Direct numeric mapping."),
    FeatureSpec(
        "Body Temperature(F)", "temperature", "feature", "°C", "verified_source_requires_conversion",
        True, "Convert Fahrenheit to Celsius only when the source unit is explicit.",
    ),
    FeatureSpec("Heart rate(bpm)", "pulse", "feature", "beats/min", "verified", True, "Alias of MaternalAI pulse."),
    FeatureSpec("Systolic Blood Pressure(mm Hg)", "systolic_blood_pressure", "feature", "mmHg", "verified", True, "Keep separate from diastolic pressure."),
    FeatureSpec("Diastolic Blood Pressure(mm Hg)", "diastolic_blood_pressure", "feature", "mmHg", "verified", True, "Keep separate from systolic pressure."),
    FeatureSpec("BMI(kg/m 2)", "bmi", "feature", "kg/m²", "verified", True, "Must be extracted or supplied explicitly; never infer from weight alone."),
    FeatureSpec("Blood Glucose(HbA1c)", "hba1c", "feature", "%", "verified_source_requires_conversion", True, "Source values are treated as IFCC mmol/mol and converted to NGSP %."),
    FeatureSpec("Blood Glucose(Fasting hour-mg/dl)", "fasting_blood_glucose", "feature", "mg/dL", "verified_source_requires_conversion", True, "Source values are treated as mmol/L and converted to mg/dL; the source header is inconsistent."),
    FeatureSpec("Status", "status", "target", None, "benchmark_label_contract_approved", False, "Benchmark target only; never an inference feature or clinical diagnosis."),
)

IDENTIFIER_COLUMNS = ("Patient ID", "Name")


def _normalise_column(value: str) -> str:
    return " ".join(value.replace("\ufeff", "").strip().split()).lower()


def schema_by_source_column() -> dict[str, FeatureSpec]:
    return {spec.source_column: spec for spec in FEATURE_SCHEMA}


def validate_headers(headers: list[str]) -> list[str]:
    """Return schema errors without inspecting any patient-level values."""
    expected = {spec.source_column for spec in FEATURE_SCHEMA} | set(IDENTIFIER_COLUMNS)
    present = {_normalise_column(header) for header in headers}
    return [
        f"Missing required column: {column}"
        for column in sorted(expected)
        if _normalise_column(column) not in present
    ]


def blocked_features() -> list[str]:
    return [spec.canonical_key for spec in FEATURE_SCHEMA if not spec.model_allowed and spec.role == "feature"]


def prepare_model_row(row: Mapping[str, str], *, include_unresolved: bool = False) -> dict[str, str]:
    """Map a source row to canonical names, rejecting unresolved units by default."""
    missing = validate_headers(list(row.keys()))
    if missing:
        raise SchemaBlockedError("; ".join(missing))
    if not include_unresolved:
        blocked = blocked_features()
        if blocked:
            raise SchemaBlockedError(
                "Model input is blocked until these units are resolved: " + ", ".join(blocked)
            )
    source_by_normalised = {_normalise_column(key): value for key, value in row.items()}
    return {
        spec.canonical_key: source_by_normalised[_normalise_column(spec.source_column)].strip()
        for spec in FEATURE_SCHEMA
        if spec.role == "feature" and (include_unresolved or spec.model_allowed)
    }

