import io

import fitz
from fastapi.testclient import TestClient

from main import app
from app.services.ocr_service import extract_pdf_text
from app.services.extraction_service import extract_fields
from app.services.processing_service import process_fields

client = TestClient(app)


def make_pdf(text: str = "MaternalAI test report") -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    buffer = io.BytesIO()
    document.save(buffer, deflate=True)
    document.close()
    return buffer.getvalue()


def test_extract_pdf_text_returns_page_count_without_document_closed_error():
    text, page_count = extract_pdf_text(make_pdf())

    assert isinstance(text, str)
    assert page_count == 1
    assert "Materna" in text


def test_ocr_endpoint_returns_specified_response_shape():
    response = client.post("/api/ocr", files={"file": ("report.pdf", make_pdf(), "application/pdf")})

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["filename"] == "report.pdf"
    assert response.json()["page_count"] == 1
    assert response.json()["character_count"] > 0
    assert "extracted_text" in response.json()


def test_ocr_endpoint_rejects_empty_file():
    response = client.post("/api/ocr", files={"file": ("empty.png", b"", "image/png")})

    assert response.status_code == 400
    assert response.json()["detail"] == "The uploaded file is empty."


def test_ocr_endpoint_rejects_unsupported_extension():
    response = client.post("/api/ocr", files={"file": ("report.txt", b"text", "text/plain")})

    assert response.status_code == 400
    assert "Unsupported file type" in response.json()["detail"]


def test_extraction_returns_traceable_values_and_missing_fields():
    text = "Patient ID TEST-0001\nAge 28 years\nGestational Age 24 weeks\nBlood Pressure 112/74 mmHg\nHemoglobin (Hb) 11.2 g/dL\nWeight 64.5 kg"

    result = extract_fields(text)
    fields = {field["key"]: field for field in result["fields"]}

    assert result["field_count"] == 6
    assert fields["blood_pressure"]["value"] == "112/74"
    assert fields["blood_pressure"]["source_text"] == "Blood Pressure 112/74 mmHg"
    assert fields["blood_pressure"]["verification_status"] == "unverified"
    assert "Fasting blood glucose" in result["missing_fields"]


def test_extraction_endpoint_accepts_ocr_text():
    response = client.post("/api/extraction", json={"extracted_text": "Patient ID TEST-0001\nAge 28 years"})

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["fields"][0]["value"] == "TEST-0001"


def test_processing_flags_missing_out_of_range_and_converts_units():
    fields = [
        {"key": "age", "label": "Age", "value": "28", "original_value": "28", "unit": "years"},
        {"key": "temperature", "label": "Temperature", "value": "98.6 F", "original_value": "98.6 F", "unit": "°C"},
        {"key": "blood_pressure", "label": "Blood pressure", "value": "70/120", "original_value": "70/120", "unit": "mmHg"},
        {"key": "fasting_blood_glucose", "label": "Fasting blood glucose", "value": None, "original_value": None, "unit": "mg/dL"},
    ]

    result = process_fields(fields)
    processed = {field["key"]: field for field in result["fields"]}

    assert processed["temperature"]["unit"] == "°C"
    assert processed["temperature"]["numeric_value"] == 37.0
    assert "Converted Fahrenheit to °C." in processed["temperature"]["issues"]
    assert processed["fasting_blood_glucose"]["status"] == "missing"
    assert result["summary"]["incomplete"] is True
    assert "Systolic pressure must be greater than diastolic pressure." in result["summary"]["inconsistent_values"]


def test_processing_endpoint_encodes_categorical_and_preserves_original():
    response = client.post("/api/processing", json={
        "fields": [
            {
                "key": "urine_protein",
                "label": "Urine protein",
                "value": "++",
                "original_value": "++",
                "unit": None,
                "confidence": "rule_match",
                "verification_status": "verified",
            }
        ]
    })

    assert response.status_code == 200
    assert response.json()["fields"][0]["categorical_value"] == 2
