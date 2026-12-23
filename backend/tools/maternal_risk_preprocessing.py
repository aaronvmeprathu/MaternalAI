"""Conservative preprocessing adapter for the audited maternal-risk schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .maternal_risk_schema import FEATURE_SCHEMA, blocked_features, validate_headers


SAFE_FEATURES = tuple(spec.canonical_key for spec in FEATURE_SCHEMA if spec.model_allowed)


@dataclass(frozen=True)
class PreprocessedRow:
    features: dict[str, float]
    target: str
    withheld_features: tuple[str, ...]
    issues: tuple[str, ...]
    training_ready: bool
    raw_values: dict[str, float]
    conversion_trace: dict[str, str]


def _number(value: str, field: str) -> float:
    try:
        return float(value.strip())
    except (AttributeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric: {value!r}") from exc


def _source_values(row: Mapping[str, str]) -> dict[str, str]:
    normalised = {" ".join(key.strip().split()).lower(): value for key, value in row.items()}
    return {
        spec.canonical_key: normalised[" ".join(spec.source_column.strip().split()).lower()].strip()
        for spec in FEATURE_SCHEMA
    }


def preprocess_row(row: Mapping[str, str]) -> PreprocessedRow:
    """Canonicalize one source row without silently correcting invalid values.

    Source glucose values are converted explicitly into project units. This
    preprocessing is approved for benchmark classification only, never clinical
    diagnosis or prediction of a specific pregnancy complication.
    """
    errors = validate_headers(list(row.keys()))
    if errors:
        raise ValueError("; ".join(errors))

    values = _source_values(row)
    features = {
        "age": _number(values["age"], "Age"),
        "pulse": _number(values["pulse"], "Heart rate(bpm)"),
        "systolic_blood_pressure": _number(values["systolic_blood_pressure"], "Systolic blood pressure"),
        "diastolic_blood_pressure": _number(values["diastolic_blood_pressure"], "Diastolic blood pressure"),
        "bmi": _number(values["bmi"], "BMI"),
    }
    temperature_f = _number(values["temperature"], "Body Temperature(F)")
    features["temperature"] = round((temperature_f - 32.0) * 5.0 / 9.0, 2)
    hba1c_ifcc = _number(values["hba1c"], "Blood Glucose(HbA1c)")
    fasting_glucose_mmol = _number(values["fasting_blood_glucose"], "Blood Glucose(Fasting hour-mg/dl)")
    if not 20.0 <= hba1c_ifcc <= 200.0:
        issues = ["HbA1c source value is outside the supported IFCC mmol/mol range."]
    else:
        issues = []
    if not 1.0 <= fasting_glucose_mmol <= 40.0:
        issues.append("Fasting glucose source value is outside the supported mmol/L range.")
    features["hba1c"] = round((0.09148 * hba1c_ifcc) + 2.152, 2)
    features["fasting_blood_glucose"] = round(fasting_glucose_mmol * 18.0, 2)

    systolic = features["systolic_blood_pressure"]
    diastolic = features["diastolic_blood_pressure"]
    if systolic <= diastolic:
        issues.append("Systolic blood pressure must be greater than diastolic blood pressure.")
    target = values["status"].strip().lower()
    if target not in {"low risk", "mid risk", "high risk"}:
        issues.append(f"Unrecognized target label: {target!r}")

    return PreprocessedRow(
        features=features,
        target=target,
        withheld_features=(),
        issues=tuple(issues),
        training_ready=not issues,
        raw_values={
            "temperature_f": temperature_f,
            "hba1c_ifcc_mmol_mol": hba1c_ifcc,
            "fasting_glucose_mmol_l": fasting_glucose_mmol,
        },
        conversion_trace={
            "temperature": "(F - 32) * 5 / 9 -> °C",
            "hba1c": "(0.09148 * IFCC mmol/mol) + 2.152 -> NGSP %",
            "fasting_blood_glucose": "mmol/L * 18.0 -> mg/dL",
        },
    )


def preprocessing_manifest() -> dict:
    """Return a machine-readable record of the current preprocessing policy."""
    return {
        "canonical_features": list(SAFE_FEATURES),
        "temperature_conversion": "Fahrenheit to Celsius",
        "withheld_features": [],
        "training_ready": True,
        "benchmark_only": True,
        "clinical_use_allowed": False,
        "blocking_reasons": [],
        "limitations": [
            "The source labels are not independently clinically validated.",
            "Performance is benchmark label-reproduction performance only.",
        ],
        "conversions": {
            "temperature": "Fahrenheit to Celsius",
            "hba1c": "IFCC mmol/mol to NGSP %",
            "fasting_blood_glucose": "mmol/L to mg/dL",
        },
    }

