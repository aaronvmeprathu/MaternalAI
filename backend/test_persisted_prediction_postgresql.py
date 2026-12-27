"""Opt-in disposable PostgreSQL prediction API integration test."""

import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.auth.security import hash_password
from app.models import (AuditLog, BenchmarkPrediction, ClinicalRecord, ClinicalValue,
                        MedicalReport, OCRResult, Patient, RefreshToken, Role, SHAPExplanation, User)
from app.services.persisted_prediction_service import create_prediction
from main import app
from test_benchmark_inference import write_model


def test_disposable_postgresql_authenticated_prediction_and_concurrency(tmp_path, monkeypatch):
    raw = os.getenv("MATERNALAI_TEST_DATABASE_URL")
    if not raw:
        pytest.skip("MATERNALAI_TEST_DATABASE_URL is not configured")
    url = make_url(raw)
    assert url.get_backend_name() == "postgresql"
    assert (url.database or "").startswith("maternalai_test_")
    assert url.host in {"localhost", "127.0.0.1", "::1"}
    engine = create_engine(raw, future=True)
    ids = {}
    created_role_id = None
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "8f3b4e7c1a2d"
            for table in ("users", "patients", "medical_reports", "clinical_records", "benchmark_predictions"):
                assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0
        monkeypatch.setenv("MATERNALAI_DATABASE_URL", raw)
        monkeypatch.setenv("MATERNALAI_JWT_SECRET", secrets.token_urlsafe(48))
        monkeypatch.setenv("MATERNALAI_MODEL_PATH", str(write_model(tmp_path)))
        prefix = "phase5d-ml-" + uuid4().hex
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
            session.flush()
            patient = Patient(owner_user_id=user.id, patient_reference=prefix)
            session.add(patient)
            session.flush()
            report = MedicalReport(patient_id=patient.id, uploaded_by_user_id=user.id,
                                   original_filename="synthetic.pdf", media_type="application/pdf",
                                   storage_key=prefix + "/synthetic.pdf", sha256="a" * 64,
                                   size_bytes=10, status="uploaded")
            session.add(report)
            session.flush()
            ocr = OCRResult(report_id=report.id, attempt_number=1, engine_name="synthetic",
                            status="completed", extracted_text="synthetic", character_count=9)
            session.add(ocr)
            session.flush()
            record = ClinicalRecord(report_id=report.id, source_ocr_result_id=ocr.id,
                                    version=1, status="finalized", reviewed_by_user_id=user.id,
                                    finalized_by_user_id=user.id)
            from datetime import datetime, timezone
            record.reviewed_at = record.finalized_at = datetime.now(timezone.utc)
            session.add(record)
            session.flush()
            rows = {
                "age": (28, "years", "28"), "temperature": (37, "°C", "37"),
                "pulse": (80, "beats/min", "80"), "blood_pressure": (120, "mmHg", "120/70"),
                "bmi": (24, "kg/m²", "24"), "hba1c": (5.9, "%", "5.9"),
                "fasting_blood_glucose": (104.4, "mg/dL", "104.4"),
            }
            for key, (number, unit, original) in rows.items():
                session.add(ClinicalValue(clinical_record_id=record.id, field_key=key, label=key,
                                          original_value=original, original_unit=unit,
                                          canonical_numeric_value=number, canonical_unit=unit,
                                          verification_status="verified_original", verified_by_user_id=user.id,
                                          verified_at=datetime.now(timezone.utc)))
            session.commit()
            ids = {"user": user.id, "patient": patient.id, "report": report.id,
                   "ocr": ocr.id, "record": record.id}
        # A caller-owned rollback removes prediction, explanation and audit.
        with Session(engine) as session:
            actor = session.scalar(select(User).where(User.id == ids["user"]))
            create_prediction(session, record_id=ids["record"], user=actor)
            session.rollback()
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(BenchmarkPrediction).where(
                BenchmarkPrediction.clinical_record_id == ids["record"])) == 0
        with TestClient(app) as client:
            login = client.post("/api/auth/login", json={"email": prefix + "@example.test", "password": password})
            assert login.status_code == 200
            headers = {"Authorization": "Bearer " + login.json()["access_token"]}
            base = f"/api/clinical-records/{ids['record']}"
            assert client.get(base + "/prediction-eligibility", headers=headers).json()["eligible"]
            barrier = Barrier(2, timeout=10)
            def worker():
                with TestClient(app) as other_client:
                    barrier.wait()
                    return other_client.post(base + "/predictions", headers=headers, json={}).status_code
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(worker) for _ in range(2)]
                assert sorted(f.result(timeout=30) for f in futures) == [201, 409]
            history = client.get(base + "/predictions", headers=headers)
            assert history.status_code == 200 and len(history.json()["predictions"]) == 1
            prediction = history.json()["predictions"][0]
            detail = client.get(f"/api/predictions/{prediction['id']}", headers=headers)
            explanation = client.get(f"/api/predictions/{prediction['id']}/explanation", headers=headers)
            assert detail.status_code == explanation.status_code == 200
            assert explanation.json()["class_order"] == ["low risk", "mid risk", "high risk"]
            assert client.get(base + "/predictions").status_code == 401
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(SHAPExplanation).join(BenchmarkPrediction).where(
                BenchmarkPrediction.clinical_record_id == ids["record"])) == 1
            audits = session.scalars(select(AuditLog).where(AuditLog.actor_user_id == ids["user"])).all()
            assert len(audits) == 1 and set(audits[0].metadata_json) == {"clinical_record_id", "report_id", "model_version"}
        print("PASS live PostgreSQL authenticated prediction, SHAP, duplicate concurrency, rollback and privacy")
    finally:
        try:
            if ids:
                with engine.begin() as conn:
                    conn.execute(delete(AuditLog).where(AuditLog.actor_user_id == ids["user"]))
                    conn.execute(delete(SHAPExplanation).where(SHAPExplanation.prediction_id.in_(
                        select(BenchmarkPrediction.id).where(BenchmarkPrediction.clinical_record_id == ids["record"]))))
                    conn.execute(delete(BenchmarkPrediction).where(BenchmarkPrediction.clinical_record_id == ids["record"]))
                    conn.execute(delete(ClinicalValue).where(ClinicalValue.clinical_record_id == ids["record"]))
                    conn.execute(delete(ClinicalRecord).where(ClinicalRecord.id == ids["record"]))
                    conn.execute(delete(OCRResult).where(OCRResult.id == ids["ocr"]))
                    conn.execute(delete(MedicalReport).where(MedicalReport.id == ids["report"]))
                    conn.execute(delete(Patient).where(Patient.id == ids["patient"]))
                    conn.execute(delete(RefreshToken).where(RefreshToken.user_id == ids["user"]))
                    conn.execute(delete(User).where(User.id == ids["user"]))
                    if created_role_id:
                        conn.execute(delete(Role).where(Role.id == created_role_id))
                with engine.connect() as conn:
                    assert conn.scalar(select(func.count()).select_from(User).where(User.id == ids["user"])) == 0
                print("PASS live PostgreSQL synthetic cleanup")
        finally:
            engine.dispose()
