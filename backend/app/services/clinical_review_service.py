"""Pure helpers that preserve OCR, human review, and canonical values separately."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Mapping


def create_review_state(field: Mapping[str, object]) -> dict:
    original_value = field.get("original_value", field.get("value"))
    original_unit = field.get("unit")
    return {
        "key": field.get("key"),
        "label": field.get("label"),
        "source_text": field.get("source_text"),
        "original": {"value": original_value, "unit": original_unit},
        "reviewed": {"value": field.get("value"), "unit": field.get("unit")},
        "canonical": None,
        "correction_history": [],
    }


def apply_human_correction(state: Mapping[str, object], value: object, unit: str | None, reason: str) -> dict:
    if not reason.strip():
        raise ValueError("A reason is required for a human correction.")
    updated = deepcopy(dict(state))
    reviewed = dict(updated.get("reviewed") or {})
    updated.setdefault("correction_history", []).append({
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "previous_value": reviewed.get("value"),
        "previous_unit": reviewed.get("unit"),
        "new_value": value,
        "new_unit": unit,
        "reason": reason.strip(),
    })
    updated["reviewed"] = {"value": value, "unit": unit}
    updated["canonical"] = None
    return updated
