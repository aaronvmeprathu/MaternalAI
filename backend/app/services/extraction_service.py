import re
from dataclasses import dataclass


@dataclass(frozen=True)
class FieldRule:
    key: str
    label: str
    patterns: tuple[str, ...]
    unit: str | None = None


FIELD_RULES = (
    FieldRule("patient_id", "Patient ID", (r"patient\s*(?:id|identifier)\s*[:#-]?\s*([A-Za-z0-9][\w-]*)",)),
    FieldRule("age", "Age", (r"(?<!gestational )\bage\s*[:#-]?\s*(\d{1,3})\s*(?:years?|yrs?)?\b",), "years"),
    FieldRule("gestational_age", "Gestational age", (r"gestational\s*age\s*[:#-]?\s*(\d{1,2})\s*(?:weeks?|wks?)\b",), "weeks"),
    FieldRule("blood_pressure", "Blood pressure", (r"blood\s*pressure\s*[:#-]?\s*(\d{2,3})\s*/\s*(\d{2,3})\s*(mmhg)?",), "mmHg"),
    FieldRule("pulse", "Pulse", (r"\bpulse\s*[:#-]?\s*(\d{2,3})\s*(?:beats?\s*/\s*min|bpm)?\b",), "beats/min"),
    FieldRule("temperature", "Temperature", (r"temperature\s*[:#-]?\s*(\d{2,3}(?:\.\d+)?)\s*(?:degrees?\s*)?(?:c|°c)\b",), "°C"),
    FieldRule("haemoglobin", "Haemoglobin", (r"(?:(?<!glycated )(?<!glycosylated )(?:haemoglobin|hemoglobin)(?:\s*\(hb\))?|\bhb\b)\s*[:#-]?\s*(\d{1,2}(?:\.\d+)?)\s*(?:g\s*/\s*dl)?\b",), "g/dL"),
    FieldRule("fasting_blood_glucose", "Fasting blood glucose", (r"(?:fasting\s*)?(?:blood\s*)?(?:glucose|sugar)\s*[:#-]?\s*(\d{2,3}(?:\.\d+)?)\s*(?:mg\s*/\s*dl)?\b",), "mg/dL"),
    FieldRule("urine_protein", "Urine protein", (r"urine\s*protein\s*[:#-]?\s*(negative|positive|trace|\+{1,3})\b",)),
    FieldRule("urine_glucose", "Urine glucose", (r"urine\s*glucose\s*[:#-]?\s*(negative|positive|trace|\+{1,3})\b",)),
    FieldRule("weight", "Weight", (r"\bweight\s*[:#-]?\s*(\d{2,3}(?:\.\d+)?)\s*(kg|kgs?|kilograms?)\b",), "kg"),
    FieldRule("bmi", "BMI", ()),
    FieldRule("hba1c", "HbA1c", ()),
)


_NUMBER = r"(\d{1,3}(?:\.\d+)?)"
_BMI_LABEL = r"(?:\bBMI\b|\bbody\s+mass\s+index\b)"
_HBA1C_LABEL = r"(?:\bHbA[1iIlt]c\b|\bhemoglobin\s*A1c\b|\bhaemoglobin\s*A1c\b|\bglycated\s+h(?:ae|e)moglobin\b|\bglycosylated\s+h(?:ae|e)moglobin\b)"
_BMI_UNIT = r"kg\s*/\s*m(?:2|²)"
_HBA1C_UNIT = r"(?:mmol\s*/\s*mol|%|percent)"


def _measured_field(text: str, rule: FieldRule) -> dict[str, str | None]:
    label_pattern = _BMI_LABEL if rule.key == "bmi" else _HBA1C_LABEL
    unit_pattern = _BMI_UNIT if rule.key == "bmi" else _HBA1C_UNIT
    label = re.compile(label_pattern, re.IGNORECASE)
    found = []
    for match in label.finditer(text):
        line = _source_line(text, match).strip()
        # Only parse the text after this exact label on the same line.
        tail = text[match.end():text.find("\n", match.end()) if "\n" in text[match.end():] else len(text)]
        parsed = re.match(
            rf"\s*(?:\(\s*(?P<pre>{unit_pattern}|IFCC|NGSP)\s*\))?\s*[:=#-]?\s*{_NUMBER}\s*(?P<post>{unit_pattern})?",
            tail, re.IGNORECASE,
        )
        if parsed is None:
            found.append((None, None, line))
            continue
        number = parsed.group(2)
        pre, post = parsed.group("pre"), parsed.group("post")
        if pre and pre.upper() == "IFCC":
            pre = "mmol/mol"
        elif pre and pre.upper() == "NGSP":
            pre = "%"
        unit = post or pre
        if pre and post and re.sub(r"\s+", "", pre.lower()) != re.sub(r"\s+", "", post.lower()):
            unit = None
        if unit:
            token = re.sub(r"\s+", "", unit.lower())
            if rule.key == "bmi":
                unit = "kg/m²" if token in {"kg/m2", "kg/m²"} else None
            else:
                unit = "mmol/mol" if token == "mmol/mol" else "%" if token in {"%", "percent"} else None
        found.append((number, unit, line))
    if not found:
        return {"key": rule.key, "label": rule.label, "value": None, "unit": None,
                "source_text": None, "confidence": "not_found", "verification_status": "missing"}
    first = found[0]
    consistent = len(found) == 1 or all((value, unit) == first[:2] for value, unit, _ in found)
    valid = first[0] is not None and first[1] is not None and consistent
    return {"key": rule.key, "label": rule.label, "value": first[0] if valid else None,
            "original_value": first[0], "unit": first[1],
            "source_text": first[2], "confidence": "rule_match" if valid else "ambiguous",
            "verification_status": "unverified" if valid else "invalid_or_unresolved"}


def _source_line(text: str, match: re.Match[str]) -> str:
    start = text.rfind("\n", 0, match.start()) + 1
    end = text.find("\n", match.end())
    return text[start:] if end == -1 else text[start:end]


def extract_fields(extracted_text: str) -> dict[str, object]:
    fields: list[dict[str, str | None]] = []
    missing_fields: list[str] = []
    for rule in FIELD_RULES:
        if rule.key in {"bmi", "hba1c"}:
            measured = _measured_field(extracted_text, rule)
            fields.append(measured)
            if measured["value"] is None:
                missing_fields.append(rule.label)
            continue
        match = next((re.search(pattern, extracted_text, re.IGNORECASE) for pattern in rule.patterns), None)
        if not match:
            fields.append({
                "key": rule.key,
                "label": rule.label,
                "value": None,
                "unit": rule.unit,
                "source_text": None,
                "confidence": "not_found",
                "verification_status": "missing",
            })
            missing_fields.append(rule.label)
            continue

        if rule.key == "blood_pressure":
            value = f"{match.group(1)}/{match.group(2)}"
        else:
            value = match.group(1).strip()
        fields.append({
            "key": rule.key,
            "label": rule.label,
            "value": value,
            "original_value": value,
            "unit": rule.unit,
            "source_text": _source_line(extracted_text, match).strip(),
            "confidence": "rule_match",
            "verification_status": "unverified",
        })

    return {"success": True, "fields": fields, "field_count": len(fields) - len(missing_fields), "missing_fields": missing_fields}
