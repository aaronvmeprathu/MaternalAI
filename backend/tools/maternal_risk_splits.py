"""Leakage-safe split assignments for the audited maternal-risk dataset."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

from .audit_maternal_risk import _exclusion_reasons, _find_column, _integrity_exclusion_reasons, _normalise_header


def _group_hash(profile: tuple[str, ...]) -> str:
    return hashlib.sha256("|".join(profile).encode("utf-8")).hexdigest()[:16]


def _assign_group_splits(groups: dict[str, dict], seed: int, validation_size: float, test_size: float) -> dict[str, str]:
    rng = random.Random(seed)
    assignments: dict[str, str] = {}
    by_target: defaultdict[str, list[str]] = defaultdict(list)
    for group_id, group in groups.items():
        by_target[group["target"]].append(group_id)

    for target in sorted(by_target):
        group_ids = sorted(by_target[target])
        rng.shuffle(group_ids)
        test_count = round(len(group_ids) * test_size)
        validation_count = round(len(group_ids) * validation_size)
        for index, group_id in enumerate(group_ids):
            if index < test_count:
                assignments[group_id] = "test"
            elif index < test_count + validation_count:
                assignments[group_id] = "validation"
            else:
                assignments[group_id] = "train"
    return assignments


def prepare_split_assignments(
    source: Path,
    output_dir: Path,
    *,
    seed: int = 42,
    validation_size: float = 0.15,
    test_size: float = 0.15,
) -> dict:
    """Create split assignments without writing patient identifiers or values."""
    if validation_size < 0 or test_size < 0 or validation_size + test_size >= 1:
        raise ValueError("validation_size and test_size must be non-negative and sum to less than 1")

    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV has no header row")
        headers = reader.fieldnames
        age_column = _find_column(headers, "Age")
        temperature_column = _find_column(headers, "Body Temperature(F)")
        systolic_column = _find_column(headers, "Systolic Blood Pressure(mm Hg)")
        diastolic_column = _find_column(headers, "Diastolic Blood Pressure(mm Hg)")
        status_column = _find_column(headers, "Status")
        identifier_columns = {header for header in headers if _normalise_header(header) in {"patient id", "name"}}
        profile_columns = [header for header in headers if header not in identifier_columns and header != status_column]

        groups: dict[str, dict] = {}
        conflicting_groups: set[str] = set()
        exclusions: list[dict] = []
        published_exclusions: list[dict] = []
        integrity_exclusions: list[dict] = []
        total_rows = 0
        for source_row, raw_row in enumerate(reader, start=2):
            total_rows += 1
            row = {header: (raw_row.get(header) or "").strip() for header in headers}
            columns = {"age": age_column, "temperature": temperature_column, "systolic": systolic_column, "diastolic": diastolic_column}
            published_reasons = _exclusion_reasons(row, columns)
            integrity_reasons = _integrity_exclusion_reasons(row, columns)
            if published_reasons or integrity_reasons:
                exclusion_type = "published" if published_reasons else "integrity"
                reasons = published_reasons or integrity_reasons
                exclusions.append({"source_row": source_row, "exclusion_type": exclusion_type, "reasons": reasons})
                if published_reasons:
                    published_exclusions.append({"source_row": source_row, "reasons": published_reasons})
                elif integrity_reasons:
                    integrity_exclusions.append({"source_row": source_row, "reasons": integrity_reasons})
                continue
            profile = tuple(row[column] for column in profile_columns)
            group_id = _group_hash(profile)
            target = row[status_column].lower()
            if group_id in groups and groups[group_id]["target"] != target:
                conflicting_groups.add(group_id)
            groups.setdefault(group_id, {"target": target, "source_rows": []})["source_rows"].append(source_row)

    if conflicting_groups:
        raise ValueError(
            "Conflicting target labels found for "
            f"{len(conflicting_groups)} clinical feature profile(s); "
            "source rows were not modified."
        )

    group_splits = _assign_group_splits(groups, seed, validation_size, test_size)
    assignments: list[dict] = []
    for group_id in sorted(groups):
        for source_row in groups[group_id]["source_rows"]:
            assignments.append({
                "source_row": source_row,
                "split": group_splits[group_id],
                "target": groups[group_id]["target"],
                "profile_group": group_id,
            })
    assignments.sort(key=lambda item: item["source_row"])

    split_counts = Counter(item["split"] for item in assignments)
    target_split_counts = Counter((item["split"], item["target"]) for item in assignments)
    manifest = {
        "source_filename": source.name,
        "source_modified": False,
        "seed": seed,
        "requested_validation_size": validation_size,
        "requested_test_size": test_size,
        "total_source_rows": total_rows,
        "excluded_rows": len(exclusions),
        "published_excluded_rows": len(published_exclusions),
        "integrity_excluded_rows": len(integrity_exclusions),
        "retained_rows": len(assignments),
        "profile_group_count": len(groups),
        "repeated_profile_group_count": sum(1 for group in groups.values() if len(group["source_rows"]) > 1),
        "split_counts": dict(sorted(split_counts.items())),
        "target_split_counts": {
            f"{split}:{target}": count
            for (split, target), count in sorted(target_split_counts.items())
        },
        "training_ready": True,
        "benchmark_only": True,
        "clinical_use_allowed": False,
        "blocking_reasons": [],
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / "split_assignments.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["source_row", "split", "target", "profile_group"])
        writer.writeheader()
        writer.writerows(assignments)
    (output_dir / "split_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    with (output_dir / "split_exclusions.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["source_row", "exclusion_type", "reasons"])
        writer.writeheader()
        writer.writerows(exclusions)
    with (output_dir / "split_integrity_exclusions.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["source_row", "reason_code", "reasons"])
        writer.writeheader()
        for item in integrity_exclusions:
            writer.writerow({
                "source_row": item["source_row"],
                "reason_code": "INVALID_BP_ORDER",
                "reasons": "; ".join(item["reasons"]),
            })
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    print(json.dumps(prepare_split_assignments(args.source, args.output_dir, seed=args.seed), indent=2))


if __name__ == "__main__":
    main()

