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
    FieldRule("haemoglobin", "Haemoglobin", (r"(?:(?:haemoglobin|hemoglobin)(?:\s*\(hb\))?|\bhb\b)\s*[:#-]?\s*(\d{1,2}(?:\.\d+)?)\s*(?:g\s*/\s*dl)?\b",), "g/dL"),
    FieldRule("fasting_blood_glucose", "Fasting blood glucose", (r"(?:fasting\s*)?(?:blood\s*)?(?:glucose|sugar)\s*[:#-]?\s*(\d{2,3}(?:\.\d+)?)\s*(?:mg\s*/\s*dl)?\b",), "mg/dL"),
    FieldRule("urine_protein", "Urine protein", (r"urine\s*protein\s*[:#-]?\s*(negative|positive|trace|\+{1,3})\b",)),
    FieldRule("urine_glucose", "Urine glucose", (r"urine\s*glucose\s*[:#-]?\s*(negative|positive|trace|\+{1,3})\b",)),
    FieldRule("weight", "Weight", (r"\bweight\s*[:#-]?\s*(\d{2,3}(?:\.\d+)?)\s*(kg|kgs?|kilograms?)\b",), "kg"),
)


def _source_line(text: str, match: re.Match[str]) -> str:
    start = text.rfind("\n", 0, match.start()) + 1
    end = text.find("\n", match.end())
    return text[start:] if end == -1 else text[start:end]


def extract_fields(extracted_text: str) -> dict[str, object]:
    fields: list[dict[str, str | None]] = []
    missing_fields: list[str] = []
    for rule in FIELD_RULES:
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
