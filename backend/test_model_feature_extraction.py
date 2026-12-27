"""Synthetic OCR-field and canonical model-feature regression checks."""

import pytest

from app.services.extraction_service import extract_fields
from app.services.processing_service import process_fields
from app.services.clinical_review_service import correct_clinical_value
from test_clinical_review_service import review_context, make_record, get_value  # noqa: F401
from test_clinical_record_api import clinical_record_api, setup_record, client_for, clear_overrides  # noqa: F401


def fields(text):
    return {field["key"]: field for field in extract_fields(text)["fields"]}


@pytest.mark.parametrize("label", ["HbA1c", "Hemoglobin A1c", "Haemoglobin A1c",
                                    "Glycated Hemoglobin", "Glycosylated Hemoglobin"])
def test_hba1c_labels_never_become_ordinary_haemoglobin(label):
    result = fields(f"{label}: 5.9 %")
    assert result["hba1c"]["value"] == "5.9"
    assert result["hba1c"]["unit"] == "%"
    assert result["haemoglobin"]["value"] is None


def test_bmi_and_ifcc_provenance_and_canonical_conversion():
    extracted = extract_fields("Body Mass Index (kg/m2): 24.2\nHbA1c (IFCC): 42 mmol/mol")
    original = {field["key"]: field for field in extracted["fields"]}
    normalized = {field["key"]: field for field in process_fields(extracted["fields"])["fields"]}
    assert original["bmi"]["value"] == "24.2"
    assert original["bmi"]["unit"] == "kg/m²"
    assert original["hba1c"]["value"] == "42"
    assert original["hba1c"]["unit"] == "mmol/mol"
    assert normalized["bmi"]["numeric_value"] == 24.2
    assert normalized["hba1c"]["numeric_value"] == pytest.approx(5.99)
    assert normalized["hba1c"]["unit"] == "%"



def test_hba1c_label_accepts_common_ocr_confusion_without_matching_haemoglobin():
    extracted = fields('Hemoglobin: 11.2 g/dL\nHbAic: 5.9%')
    assert extracted['haemoglobin']['value'] == '11.2'
    assert extracted['hba1c']['value'] == '5.9'
    assert extracted['hba1c']['unit'] == '%'
    assert extracted['hba1c']['source_text'] == 'HbAic: 5.9%'
def test_missing_ambiguous_conflicting_and_invalid_values_are_not_fabricated():
    absent = fields("Haemoglobin: 12 g/dL\nWeight: 60 kg")
    assert absent["hba1c"]["verification_status"] == "missing"
    assert absent["bmi"]["verification_status"] == "missing"
    assert absent["haemoglobin"]["value"] == "12"
    ambiguous = fields("BMI: 24\nHbA1c: 42")
    assert ambiguous["bmi"]["verification_status"] == "invalid_or_unresolved"
    assert ambiguous["hba1c"]["verification_status"] == "invalid_or_unresolved"
    assert ambiguous["hba1c"]["original_value"] == "42"
    conflicting = fields("BMI: 24 kg/m2\nBMI: 30 kg/m2\nHbA1c: 5.9 %\nHbA1c: 8.2 %")
    assert conflicting["bmi"]["verification_status"] == "invalid_or_unresolved"
    assert conflicting["hba1c"]["verification_status"] == "invalid_or_unresolved"
    invalid = {field["key"]: field for field in process_fields(
        extract_fields("HbA1c: 250 mmol/mol")["fields"])["fields"]}
    assert invalid["hba1c"]["issues"]


def test_correction_normalizes_bmi_and_ifcc_without_changing_ocr(review_context):
    session, _, users, _ = review_context
    _, _, record = make_record(review_context, text="Age: 28 years\nBMI: 24 kg/m2\nHbA1c: 5.9 %")
    bmi = get_value(session, record, "bmi")
    hba1c = get_value(session, record, "hba1c")
    original = (bmi.original_value, bmi.original_unit, hba1c.original_value, hba1c.original_unit)
    correct_clinical_value(session, clinical_record_id=record.id, clinical_value_id=bmi.id,
                           user=users["owner"], corrected_value="25", corrected_unit="kg/m²", reason="synthetic correction")
    correct_clinical_value(session, clinical_record_id=record.id, clinical_value_id=hba1c.id,
                           user=users["owner"], corrected_value="42", corrected_unit="mmol/mol", reason="synthetic correction")
    assert bmi.canonical_numeric_value == 25 and bmi.canonical_unit == "kg/m²"
    assert hba1c.canonical_numeric_value == pytest.approx(5.99) and hba1c.canonical_unit == "%"
    assert bmi.verification_status == hba1c.verification_status == "corrected"
    assert (bmi.original_value, bmi.original_unit, hba1c.original_value, hba1c.original_unit) == original


def test_invalid_blood_pressure_is_not_marked_ready(review_context):
    session, _, _, _ = review_context
    _, _, record = make_record(review_context, text="Blood pressure: 70/120 mmHg")
    bp = get_value(session, record, "blood_pressure")
    assert bp.verification_status == "invalid_or_unresolved"


def test_invalid_hba1c_preserves_original_without_canonical_value(review_context):
    session, _, _, _ = review_context
    _, _, record = make_record(review_context, text="HbA1c: 250 mmol/mol")
    value = get_value(session, record, "hba1c")
    assert value.original_value == "250" and value.original_unit == "mmol/mol"
    assert value.verification_status == "invalid_or_unresolved"
    assert value.canonical_numeric_value is None


def test_missing_bmi_and_hba1c_can_be_corrected_then_verified_via_api(clinical_record_api):
    context = clinical_record_api
    report, ocr = setup_record(context)
    app, client = client_for(context, "owner")
    try:
        created = client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id})
        assert created.status_code == 201, created.text
        record_id = created.json()["id"]
        values = {value["field_key"]: value for value in created.json()["values"]}
        assert values["bmi"]["verification_status"] == values["hba1c"]["verification_status"] == "missing"
        started = client.post(f"/api/clinical-records/{record_id}/review/start", json={"expected_revision": 1})
        assert started.status_code == 200
        revision = started.json()["revision"]
        for key, reviewed, unit in (("bmi", "24", "kg/m²"), ("hba1c", "41", "mmol/mol")):
            updated = client.patch(f"/api/clinical-records/{record_id}/values/{values[key]['id']}",
                                   json={"reviewed_value": reviewed, "reviewed_unit": unit,
                                         "reason": "Synthetic human correction", "expected_revision": revision})
            assert updated.status_code == 200, updated.text
            assert updated.json()["verification_status"] == "corrected"
            revision = updated.json()["revision"]
            verified = client.post(f"/api/clinical-records/{record_id}/values/{values[key]['id']}/verify",
                                   json={"expected_revision": revision, "disposition": "verified_corrected"})
            assert verified.status_code == 200, verified.text
            revision = verified.json()["revision"]
        review = client.get(f"/api/clinical-records/{record_id}/review")
        assert review.status_code == 200
        reviewed_values = {value["field_key"]: value for value in review.json()["values"]}
        assert reviewed_values["bmi"]["canonical_numeric_value"] == 24
        assert reviewed_values["hba1c"]["canonical_numeric_value"] == 5.9
        assert reviewed_values["bmi"]["verification_status"] == reviewed_values["hba1c"]["verification_status"] == "verified_corrected"
        assert reviewed_values["bmi"]["original_value"] is None
        assert reviewed_values["hba1c"]["original_value"] is None
    finally:
        clear_overrides(app)
