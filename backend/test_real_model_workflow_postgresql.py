"""Opt-in real-artifact, real-OCR synthetic PostgreSQL workflow."""

import io
import hashlib
import os
import secrets
import shutil
from pathlib import Path
from uuid import uuid4

import fitz
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.auth.security import hash_password
from app.models import (AuditLog, BenchmarkPrediction, ClinicalRecord, ClinicalRecordLifecycleEvent,
                        ClinicalValue, ClinicalValueVerificationEvent, CorrectionEvent, MedicalReport,
                        OCRResult, Patient, RefreshToken, Role, SHAPExplanation, User)
from app.services.benchmark_inference_service import load_compatible_model
from app.services.report_storage_service import ReportStorageService
from main import app


def synthetic_pdf(*, complete: bool) -> bytes:
    lines = ["SYNTHETIC ANTENATAL REPORT - TEST ONLY", "Age: 28 years",
             "Blood pressure: 120/70 mmHg", "Pulse: 80 bpm", "Temperature: 37 C",
             "Fasting blood glucose: 104.4 mg/dL"]
    if complete:
        lines += ["BMI: 24 kg/m2", "HbA1c: 41 mmol/mol"]
    document = fitz.open()
    page = document.new_page()
    for index, line in enumerate(lines):
        page.insert_text((72, 90 + index * 55), line, fontsize=17)
    output = io.BytesIO()
    document.save(output)
    document.close()
    return output.getvalue()


def test_real_model_ocr_to_persisted_prediction_postgresql(tmp_path, monkeypatch):
    raw = os.getenv("MATERNALAI_TEST_DATABASE_URL")
    approved_path = os.getenv("MATERNALAI_MODEL_PATH")
    if not raw or not approved_path:
        pytest.skip("Disposable PostgreSQL URL and approved model path are required")
    url = make_url(raw)
    assert url.get_backend_name() == "postgresql"
    assert (url.database or "").startswith("maternalai_test_")
    assert url.host in {"localhost", "127.0.0.1", "::1"}
    load_compatible_model(Path(approved_path))
    engine = create_engine(raw, future=True)
    storage_dir = tmp_path / "private-reports"
    ids = {}
    created_role_id = None
    keys = []
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "8f3b4e7c1a2d"
            for table in ("users", "patients", "medical_reports", "clinical_records", "benchmark_predictions"):
                assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0
        monkeypatch.setenv("MATERNALAI_DATABASE_URL", raw)
        monkeypatch.setenv("MATERNALAI_JWT_SECRET", secrets.token_urlsafe(48))
        monkeypatch.setenv("MATERNALAI_REPORT_STORAGE_DIR", str(storage_dir))
        prefix = "real-model-e2e-" + uuid4().hex
        password = secrets.token_urlsafe(18)
        with Session(engine, expire_on_commit=False) as session:
            role = session.scalar(select(Role).where(Role.name == "clinician"))
            if role is None:
                role = Role(name="clinician")
                session.add(role)
                session.flush()
                created_role_id = role.id
            user = User(email=prefix + "@example.test", password_hash=hash_password(password), roles=[role])
            session.add(user)
            session.commit()
            ids["user"] = user.id
        with TestClient(app) as client:
            login = client.post("/api/auth/login", json={"email": prefix + "@example.test", "password": password})
            assert login.status_code == 200
            headers = {"Authorization": "Bearer " + login.json()["access_token"]}
            patient = client.post("/api/patients", headers=headers, json={"patient_reference": prefix})
            assert patient.status_code == 201, patient.text
            ids["patient"] = patient.json()["id"]
            predictions = []
            for complete in (True, False):
                upload = client.post(f"/api/patients/{ids['patient']}/reports", headers=headers,
                                     files={"file": ("synthetic.pdf", synthetic_pdf(complete=complete), "application/pdf")})
                assert upload.status_code == 201, upload.text
                report_id = upload.json()["id"]
                ocr = client.post(f"/api/reports/{report_id}/ocr", headers=headers)
                assert ocr.status_code == 200, ocr.text
                ocr_id = ocr.json()["ocr_result_id"]
                ocr_text = client.get(f"/api/reports/{report_id}/ocr/{ocr_id}", headers=headers)
                assert ocr_text.status_code == 200 and ocr_text.json()["extracted_text"]
                extracted = client.post(f"/api/reports/{report_id}/ocr/{ocr_id}/extract", headers=headers)
                assert extracted.status_code == 200, extracted.text
                extracted_fields = {value["key"]: value for value in extracted.json()["fields"]}
                for key in ("bmi", "hba1c"):
                    assert extracted_fields[key]["verification_status"] == ("unverified" if complete else "missing")
                created = client.post(f"/api/reports/{report_id}/clinical-records", headers=headers,
                                      json={"ocr_result_id": ocr_id})
                assert created.status_code == 201, created.text
                record_id = created.json()["id"]
                review = client.get(f"/api/clinical-records/{record_id}/review", headers=headers)
                assert review.status_code == 200
                values = {value["field_key"]: value for value in review.json()["values"]}
                assert values["bmi"]["verification_status"] == ("unverified" if complete else "missing")
                assert values["hba1c"]["verification_status"] == ("unverified" if complete else "missing")
                assert values["blood_pressure"]["original_value"] == "120/70"
                assert values["blood_pressure"]["canonical_numeric_value"] == 120
                if complete:
                    assert values["hba1c"]["original_value"] == "41"
                    assert values["hba1c"]["original_unit"] == "mmol/mol"
                    assert values["hba1c"]["canonical_numeric_value"] == 5.9
                    assert values["hba1c"]["canonical_unit"] == "%"
                started = client.post(f"/api/clinical-records/{record_id}/review/start", headers=headers,
                                      json={"expected_revision": 1})
                assert started.status_code == 200, started.text
                revision = started.json()["revision"]
                for value in review.json()["values"]:
                    disposition = "verified_original" if value["original_value"] is not None and (
                        value["canonical_numeric_value"] is not None or value["canonical_categorical_value"] is not None
                    ) else "verified_missing"
                    verified = client.post(f"/api/clinical-records/{record_id}/values/{value['id']}/verify",
                                           headers=headers, json={"expected_revision": revision,
                                                                  "disposition": disposition})
                    assert verified.status_code == 200, verified.text
                    revision = verified.json()["revision"]
                completed = client.post(f"/api/clinical-records/{record_id}/review/complete", headers=headers,
                                        json={"expected_revision": revision})
                assert completed.status_code == 200, completed.text
                finalized = client.post(f"/api/clinical-records/{record_id}/finalize", headers=headers,
                                        json={"expected_revision": completed.json()["revision"], "confirmed": True})
                assert finalized.status_code == 200, finalized.text
                eligibility = client.get(f"/api/clinical-records/{record_id}/prediction-eligibility", headers=headers)
                assert eligibility.status_code == 200
                assert eligibility.json()["eligible"] is complete
                if complete:
                    prediction = client.post(f"/api/clinical-records/{record_id}/predictions", headers=headers, json={})
                    assert prediction.status_code == 201, prediction.text
                    explanation = client.get(f"/api/predictions/{prediction.json()['id']}/explanation", headers=headers)
                    history = client.get(f"/api/clinical-records/{record_id}/predictions", headers=headers)
                    assert explanation.status_code == history.status_code == 200
                    assert len(history.json()["predictions"]) == 1
                    assert explanation.json()["class_order"] == ["low risk", "mid risk", "high risk"]
                    snapshot = prediction.json()["input_snapshot"]
                    assert snapshot["feature_order"] == ["age", "temperature", "pulse",
                        "systolic_blood_pressure", "diastolic_blood_pressure", "bmi", "hba1c", "fasting_blood_glucose"]
                    assert snapshot["features"]["hba1c"] == 5.9
                    assert snapshot["features"]["systolic_blood_pressure"] == 120
                    assert snapshot["features"]["diastolic_blood_pressure"] == 70
                    assert snapshot["provenance"]["systolic_blood_pressure"]["clinical_value_id"] == (
                        snapshot["provenance"]["diastolic_blood_pressure"]["clinical_value_id"])
                    assert prediction.json()["model_version"] == "sha256:" + hashlib.sha256(Path(approved_path).read_bytes()).hexdigest()
                    assert prediction.json()["feature_schema_version"] == "sha256:" + hashlib.sha256(
                        (Path(approved_path).parent / "feature_schema.json").read_bytes()).hexdigest()
                    for label, probability in prediction.json()["model_probabilities"].items():
                        assert explanation.json()["base_values"][label] + sum(
                            explanation.json()["shap_values"][label].values()) == pytest.approx(probability, abs=1e-5)
                    predictions.append(prediction.json())
                    print("REAL_MODEL_RESULT", prediction.json()["prediction"], prediction.json()["model_probabilities"])
                else:
                    assert eligibility.json()["missing_features"] == ["bmi", "hba1c"]
                    denied = client.post(f"/api/clinical-records/{record_id}/predictions", headers=headers, json={})
                    assert denied.status_code == 422
                    print("PASS incomplete finalized report remains prediction-ineligible")
            assert len(predictions) == 1
            print("PASS real-model report upload, OCR, extraction, review, finalization, prediction, SHAP and history")
    finally:
        try:
            if ids.get("user"):
                with engine.begin() as conn:
                    patient_ids = conn.scalars(select(Patient.id).where(Patient.owner_user_id == ids["user"])).all()
                    report_rows = conn.execute(select(MedicalReport.id, MedicalReport.storage_key).where(
                        MedicalReport.patient_id.in_(patient_ids))).all() if patient_ids else []
                    report_ids = [row.id for row in report_rows]
                    keys = [row.storage_key for row in report_rows]
                    record_ids = conn.scalars(select(ClinicalRecord.id).where(
                        ClinicalRecord.report_id.in_(report_ids))).all() if report_ids else []
                    value_ids = conn.scalars(select(ClinicalValue.id).where(
                        ClinicalValue.clinical_record_id.in_(record_ids))).all() if record_ids else []
                    prediction_ids = conn.scalars(select(BenchmarkPrediction.id).where(
                        BenchmarkPrediction.clinical_record_id.in_(record_ids))).all() if record_ids else []
                    conn.execute(delete(AuditLog).where(AuditLog.actor_user_id == ids["user"]))
                    if prediction_ids:
                        conn.execute(delete(SHAPExplanation).where(SHAPExplanation.prediction_id.in_(prediction_ids)))
                        conn.execute(delete(BenchmarkPrediction).where(BenchmarkPrediction.id.in_(prediction_ids)))
                    if value_ids:
                        conn.execute(delete(ClinicalValueVerificationEvent).where(ClinicalValueVerificationEvent.clinical_value_id.in_(value_ids)))
                        conn.execute(delete(CorrectionEvent).where(CorrectionEvent.clinical_value_id.in_(value_ids)))
                        conn.execute(delete(ClinicalValue).where(ClinicalValue.id.in_(value_ids)))
                    if record_ids:
                        conn.execute(delete(ClinicalRecordLifecycleEvent).where(ClinicalRecordLifecycleEvent.clinical_record_id.in_(record_ids)))
                        conn.execute(delete(ClinicalRecord).where(ClinicalRecord.id.in_(record_ids)))
                    if report_ids:
                        conn.execute(delete(OCRResult).where(OCRResult.report_id.in_(report_ids)))
                        conn.execute(delete(MedicalReport).where(MedicalReport.id.in_(report_ids)))
                    if patient_ids:
                        conn.execute(delete(Patient).where(Patient.id.in_(patient_ids)))
                    conn.execute(delete(RefreshToken).where(RefreshToken.user_id == ids["user"]))
                    conn.execute(delete(User).where(User.id == ids["user"]))
                    if created_role_id:
                        conn.execute(delete(Role).where(Role.id == created_role_id))
                storage = ReportStorageService(storage_dir)
                for key in keys:
                    storage.delete(key)
                if storage_dir.exists():
                    shutil.rmtree(storage_dir)
                assert not storage_dir.exists()
                with engine.connect() as conn:
                    assert conn.scalar(select(func.count()).select_from(User).where(User.id == ids["user"])) == 0
                print("PASS real-model synthetic PostgreSQL and private-file cleanup")
        finally:
            engine.dispose()
