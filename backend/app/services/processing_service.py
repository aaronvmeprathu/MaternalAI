import re
from collections import Counter


RANGES = {
    "age": (10.0, 60.0, "years"),
    "gestational_age": (0.0, 42.0, "weeks"),
    "blood_pressure": (None, None, "mmHg"),
    "pulse": (30.0, 220.0, "beats/min"),
    "temperature": (35.0, 42.0, "°C"),
    "haemoglobin": (2.0, 25.0, "g/dL"),
    "fasting_blood_glucose": (20.0, 600.0, "mg/dL"),
    "weight": (20.0, 300.0, "kg"),
    "bmi": (10.0, 80.0, "kg/m²"),
    "hba1c": (3.0, 20.0, "%"),
}

CATEGORICAL_STATES = {
    "negative": 0,
    "trace": 1,
    "positive": 2,
}


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _parse_number(value: str) -> float | None:
    match = re.search(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)", value)
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def _standardise_temperature(value: str) -> tuple[str | None, float | None, str | None]:
    lowered = value.lower().replace("°", "")
    number = _parse_number(lowered)
    if number is None:
        return None, None, "Temperature is not in numeric format."
    if re.search(r"\b(?:f|fahrenheit)\b", lowered):
        number = (number - 32.0) * 5.0 / 9.0
        return f"{number:.1f}", round(number, 2), "Converted Fahrenheit to °C."
    return f"{number:.1f}", round(number, 2), None


def _standardise_weight(value: str) -> tuple[str | None, float | None, str | None]:
    number = _parse_number(value)
    if number is None:
        return None, None, "Weight is not in numeric format."
    if re.search(r"\b(?:lb|lbs|pounds?)\b", value, re.IGNORECASE):
        number *= 0.45359237
        return f"{number:.2f}", round(number, 2), "Converted pounds to kg."
    return f"{number:.2f}", round(number, 2), None


def _categorical_value(key: str, value: str) -> int | None:
    if key not in ("urine_protein", "urine_glucose"):
        return None
    lowered = value.lower().strip()
    if lowered in CATEGORICAL_STATES:
        return CATEGORICAL_STATES[lowered]
    if re.fullmatch(r"\+{1,3}", lowered):
        return len(lowered)
    return None


def process_fields(fields: list[dict], record_id: str | None = None) -> dict:
    processed: list[dict] = []
    duplicate_keys: list[str] = []
    inconsistent_values: list[str] = []
    seen_keys = set()
    counts = Counter(field["key"] for field in fields)

    for field in fields:
        key = field["key"]
        if counts[key] > 1 and key not in duplicate_keys:
            duplicate_keys.append(key)
        if key in seen_keys:
            continue
        seen_keys.add(key)

        label = field["label"]
        original = _clean_text(field.get("original_value"))
        current = _clean_text(field.get("value"))
        unit = field.get("unit")
        issues: list[str] = []
        corrected = original is not None and current is not None and original != current
        numeric_value: float | None = None

        if current is None:
            processed.append({
                "key": key,
                "label": label,
                "original_value": original,
                "value": None,
                "numeric_value": None,
                "unit": unit,
                "categorical_value": None,
                "status": "missing",
                "issues": ["Required for a complete record; value is missing."],
                "corrected": False,
            })
            continue

        categorical_value = _categorical_value(key, current)

        if key == "temperature":
            value, numeric_value, conversion_issue = _standardise_temperature(current)
            if conversion_issue:
                issues.append(conversion_issue)
            if value is not None:
                current = value
                unit = "°C"
        elif key == "weight":
            value, numeric_value, conversion_issue = _standardise_weight(current)
            if conversion_issue:
                issues.append(conversion_issue)
            if value is not None:
                current = value
                unit = "kg"
        elif key == "blood_pressure":
            match = re.fullmatch(r"\s*(\d{2,3})\s*/\s*(\d{2,3})\s*", current)
            if not match:
                issues.append("Blood pressure is not in systolic/diastolic format.")
            else:
                systolic, diastolic = int(match.group(1)), int(match.group(2))
                numeric_value = float(systolic)
                unit = "mmHg"
                current = f"{systolic}/{diastolic}"
                if systolic <= diastolic:
                    inconsistent_values.append("Systolic pressure must be greater than diastolic pressure.")
                    issues.append("Systolic and diastolic values are inconsistent.")
                if not 50 <= systolic <= 250 or not 30 <= diastolic <= 150:
                    issues.append("Blood pressure is outside the configurable review range.")
        elif key in {"bmi", "hba1c"}:
            # These fields require an explicit recognized unit and a complete
            # numeric token. Never interpret haemoglobin or a unitless number
            # as HbA1c, or derive BMI from weight.
            token = re.sub(r"\s+", "", str(unit or "").lower())
            if not re.fullmatch(r"\d{1,3}(?:\.\d+)?", current):
                issues.append("Value is not in numeric format.")
            elif key == "bmi" and token not in {"kg/m2", "kg/m²"}:
                issues.append("BMI unit is ambiguous or unsupported.")
            elif key == "hba1c" and token not in {"%", "percent", "mmol/mol"}:
                issues.append("HbA1c unit is ambiguous or unsupported.")
            else:
                numeric_value = float(current)
                if key == "hba1c" and token == "mmol/mol":
                    if not 20.0 <= numeric_value <= 200.0:
                        issues.append("HbA1c IFCC value is outside the supported range.")
                    else:
                        numeric_value = round((0.09148 * numeric_value) + 2.152, 2)
                        issues.append("Converted HbA1c IFCC mmol/mol to NGSP %.")
                if not any(not issue.startswith("Converted ") for issue in issues):
                    lower, upper, canonical_unit = RANGES[key]
                    if not lower <= numeric_value <= upper:
                        issues.append("Value is outside the configurable review range.")
                    unit = canonical_unit
            if any(not issue.startswith("Converted ") for issue in issues):
                numeric_value = None
        elif categorical_value is not None:
            numeric_value = float(categorical_value)
        else:
            numeric_value = _parse_number(current)
            if numeric_value is None:
                issues.append("Value is not in numeric format.")
            elif key in RANGES:
                minimum, maximum, standard_unit = RANGES[key]
                if minimum is not None and maximum is not None and not minimum <= numeric_value <= maximum:
                    issues.append(f"Value is outside the configurable review range ({minimum:g}-{maximum:g} {standard_unit}).")
                unit = standard_unit

        status = "review" if issues else "valid"
        processed.append({
            "key": key,
            "label": label,
            "original_value": original,
            "value": current,
            "numeric_value": numeric_value,
            "unit": unit,
            "categorical_value": categorical_value,
            "status": status,
            "issues": issues,
            "corrected": corrected,
        })

    missing_count = sum(field["status"] == "missing" for field in processed)
    completeness_percent = round((len(processed) - missing_count) / len(processed) * 100, 1) if processed else 0.0
    duplicate_record = "patient_id" in duplicate_keys

    return {
        "success": True,
        "fields": processed,
        "summary": {
            "missing_count": missing_count,
            "completeness_percent": completeness_percent,
            "duplicate_keys": duplicate_keys,
            "inconsistent_values": inconsistent_values,
            "incomplete": missing_count > 0,
            "duplicate_record": duplicate_record,
        },
    }
