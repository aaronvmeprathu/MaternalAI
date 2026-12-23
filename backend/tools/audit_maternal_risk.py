"""Read-only audit and derived-data builder for Mathernal_Risk.csv."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Iterable


PUBLISHED_RULES = {
    "age_gt_100": "Age greater than 100 years",
    "temperature_outside_95_105_f": "Body temperature outside 95-105 F",
    "diastolic_bp_below_50": "Diastolic blood pressure below 50 mmHg",
}
INTEGRITY_RULES = {
    "INVALID_BP_ORDER": "Systolic blood pressure less than or equal to diastolic blood pressure",
}
IDENTIFIER_COLUMNS = {"patient id", "name"}


def _normalise_header(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\ufeff", "").strip()).lower()


def _number(value: str | None) -> float | None:
    if value is None:
        return None
    match = re.search(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)", value)
    return float(match.group(0)) if match else None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _find_column(headers: Iterable[str], *names: str) -> str:
    by_normalised = {_normalise_header(header): header for header in headers}
    for name in names:
        if _normalise_header(name) in by_normalised:
            return by_normalised[_normalise_header(name)]
    raise ValueError(f"Required column not found: {names[0]}")


def _exclusion_reasons(row: dict[str, str], columns: dict[str, str]) -> list[str]:
    reasons: list[str] = []
    age = _number(row.get(columns["age"]))
    temperature = _number(row.get(columns["temperature"]))
    diastolic = _number(row.get(columns["diastolic"]))
    if age is not None and age > 100:
        reasons.append(PUBLISHED_RULES["age_gt_100"])
    if temperature is not None and not 95 <= temperature <= 105:
        reasons.append(PUBLISHED_RULES["temperature_outside_95_105_f"])
    if diastolic is not None and diastolic < 50:
        reasons.append(PUBLISHED_RULES["diastolic_bp_below_50"])
    return reasons


def _integrity_exclusion_reasons(row: dict[str, str], columns: dict[str, str]) -> list[str]:
    """Return project-defined integrity exclusions, separate from published rules."""
    systolic = _number(row.get(columns["systolic"]))
    diastolic = _number(row.get(columns["diastolic"]))
    if systolic is not None and diastolic is not None and systolic <= diastolic:
        return [INTEGRITY_RULES["INVALID_BP_ORDER"]]
    return []


def audit_csv(source: Path, output_dir: Path | None = None) -> dict:
    """Audit ``source`` and optionally write derived, non-source outputs."""
    if not source.is_file():
        raise FileNotFoundError(source)

    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV has no header row")
        headers = reader.fieldnames
        columns = {
            "age": _find_column(headers, "Age"),
            "temperature": _find_column(headers, "Body Temperature(F)"),
            "systolic": _find_column(headers, "Systolic Blood Pressure(mm Hg)"),
            "diastolic": _find_column(headers, "Diastolic Blood Pressure(mm Hg)"),
            "status": _find_column(headers, "Status"),
        }
        identifier_headers = [
            header for header in headers if _normalise_header(header) in IDENTIFIER_COLUMNS
        ]
        feature_headers = [
            header for header in headers
            if header not in identifier_headers and header != columns["status"]
        ]
        rows: list[dict[str, str]] = []
        exclusions: list[dict[str, object]] = []
        integrity_exclusions: list[dict[str, object]] = []
        all_exclusions: list[dict[str, object]] = []
        target_counts: Counter[str] = Counter()
        profile_counts: Counter[tuple[str, ...]] = Counter()
        exact_rows: Counter[tuple[str, ...]] = Counter()

        for row_number, row in enumerate(reader, start=2):
            clean_row = {header: (row.get(header) or "").strip() for header in headers}
            rows.append(clean_row)
            target_counts[clean_row[columns["status"]].lower()] += 1
            exact_rows[tuple(clean_row[header] for header in headers)] += 1
            profile_counts[tuple(clean_row[header] for header in feature_headers)] += 1
            reasons = _exclusion_reasons(clean_row, columns)
            if reasons:
                exclusions.append({"source_row": row_number, "reasons": reasons})
            integrity_reasons = _integrity_exclusion_reasons(clean_row, columns)
            if integrity_reasons and not reasons:
                integrity_exclusions.append({"source_row": row_number, "reasons": integrity_reasons})
            if reasons:
                all_exclusions.append({"source_row": row_number, "exclusion_type": "published", "reasons": reasons})
            elif integrity_reasons:
                all_exclusions.append({"source_row": row_number, "exclusion_type": "integrity", "reasons": integrity_reasons})

    published_excluded_rows = {item["source_row"] for item in exclusions}
    integrity_excluded_rows = {item["source_row"] for item in integrity_exclusions}
    excluded_rows = published_excluded_rows | integrity_excluded_rows
    retained_rows = [row for index, row in enumerate(rows, start=2) if index not in excluded_rows]
    cleaned_target_counts: Counter[str] = Counter(
        row[columns["status"]].lower() for row in retained_rows
    )
    exclusion_reason_counts: Counter[str] = Counter(
        reason for item in exclusions for reason in item["reasons"]
    )
    integrity_reason_counts: Counter[str] = Counter(
        reason for item in integrity_exclusions for reason in item["reasons"]
    )
    report = {
        "audit_type": "read_only_maternal_risk_dataset_audit",
        "source_filename": source.name,
        "source_sha256": _sha256(source),
        "source_modified": False,
        "row_count": len(rows),
        "column_count": len(headers),
        "columns": headers,
        "identifier_columns_excluded": identifier_headers,
        "feature_columns": feature_headers,
        "target_column": columns["status"],
        "missing_or_blank_cells": sum(1 for row in rows for header in headers if not row[header]),
        "exact_duplicate_rows": sum(count - 1 for count in exact_rows.values() if count > 1),
        "distinct_clinical_feature_profiles": len(profile_counts),
        "repeated_clinical_feature_profiles": sum(count - 1 for count in profile_counts.values() if count > 1),
        "raw_target_counts": dict(sorted(target_counts.items())),
        "published_cleaning_rules": PUBLISHED_RULES,
        "exclusion_counts_by_rule": dict(sorted(exclusion_reason_counts.items())),
        "published_excluded_row_count": len(exclusions),
        "published_retained_row_count": len(rows) - len(published_excluded_rows),
        "integrity_cleaning_rules": INTEGRITY_RULES,
        "integrity_exclusion_counts_by_rule": dict(sorted(integrity_reason_counts.items())),
        "integrity_excluded_row_count": len(integrity_exclusions),
        "integrity_overlap_with_published_count": len(published_excluded_rows & integrity_excluded_rows),
        "excluded_row_count": len(excluded_rows),
        "retained_row_count": len(retained_rows),
        "retained_target_counts": dict(sorted(cleaned_target_counts.items())),
        "status": "derived_outputs_created" if output_dir else "audit_only",
    }
    if output_dir:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "audit_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        with (output_dir / "exclusions.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["source_row", "reasons"])
            writer.writeheader()
            for item in exclusions:
                writer.writerow({"source_row": item["source_row"], "reasons": "; ".join(item["reasons"])})
        with (output_dir / "integrity_exclusions.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["source_row", "reason_code", "reason"])
            writer.writeheader()
            for item in integrity_exclusions:
                writer.writerow({
                    "source_row": item["source_row"],
                    "reason_code": "INVALID_BP_ORDER",
                    "reason": "; ".join(item["reasons"]),
                })
        with (output_dir / "all_exclusions.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["source_row", "exclusion_type", "reasons"])
            writer.writeheader()
            for item in all_exclusions:
                writer.writerow({
                    "source_row": item["source_row"],
                    "exclusion_type": item["exclusion_type"],
                    "reasons": "; ".join(item["reasons"]),
                })
        model_headers = feature_headers + [columns["status"]]
        with (output_dir / "cleaned_model_matrix.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=model_headers)
            writer.writeheader()
            for row in retained_rows:
                writer.writerow({header: row[header] for header in model_headers})
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Path to the source CSV")
    parser.add_argument("--output-dir", type=Path, help="Directory for derived outputs; source is never modified")
    args = parser.parse_args()
    print(json.dumps(audit_csv(args.source, args.output_dir), indent=2))


if __name__ == "__main__":
    main()

