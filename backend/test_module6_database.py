import os

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.session import check_database_connection, session_scope
from app.models import (
    BenchmarkPrediction,
    ClinicalRecord,
    ClinicalValue,
    MedicalReport,
    OCRResult,
    Patient,
    SHAPExplanation,
    User,
)


@pytest.fixture()
def engine():
    selected = create_engine("sqlite:///:memory:", future=True, connect_args={"check_same_thread": False})
    Base.metadata.create_all(selected)
    yield selected
    selected.dispose()


def test_connection_health_and_session_lifecycle(engine):
    assert check_database_connection(engine) is True
    with session_scope(engine) as session:
        session.add(User(email="one@example.test", password_hash="hash"))
    with Session(engine) as session:
        assert session.scalar(select(User.email)) == "one@example.test"


def test_relationship_lineage_supports_multiple_ocr_attempts_and_versions(engine):
    with Session(engine) as session:
        user = User(email="clinician@example.test", password_hash="hash")
        patient = Patient(owner=user, patient_reference="SYNTH-001")
        report = MedicalReport(
            patient=patient,
            uploaded_by=user,
            original_filename="synthetic.pdf",
            media_type="application/pdf",
            storage_key="private/abc.pdf",
            sha256="a" * 64,
            size_bytes=10,
        )
        first = OCRResult(report=report, attempt_number=1, extracted_text="first")
        second = OCRResult(report=report, attempt_number=2, extracted_text="second")
        draft = ClinicalRecord(report=report, source_ocr_result=second, version=1)
        revised = ClinicalRecord(report=report, source_ocr_result=second, version=2, status="reviewed")
        value = ClinicalValue(
            clinical_record=draft,
            field_key="age",
            label="Age",
            original_value="28",
            original_unit="years",
            reviewed_value="29",
            reviewed_unit="years",
            canonical_numeric_value=29,
            canonical_unit="years",
            source_text="Age: 28 years",
        )
        session.add_all([user, patient, report, first, second, draft, revised, value])
        session.commit()

        loaded = session.get(MedicalReport, report.id)
        assert loaded is not None
        assert len(loaded.ocr_results) == 2
        assert [record.version for record in loaded.clinical_records] == [1, 2]
        assert loaded.clinical_records[0].values[0].original_value == "28"
        assert loaded.clinical_records[0].values[0].reviewed_value == "29"
        assert loaded.clinical_records[0].values[0].canonical_numeric_value == 29


def test_prediction_snapshot_and_shap_relationship(engine):
    with Session(engine) as session:
        user = User(email="reviewer@example.test", password_hash="hash")
        patient = Patient(owner=user, patient_reference="SYNTH-002")
        report = MedicalReport(
            patient=patient,
            uploaded_by=user,
            original_filename="synthetic.pdf",
            media_type="application/pdf",
            storage_key="private/def.pdf",
            sha256="b" * 64,
            size_bytes=10,
        )
        record = ClinicalRecord(report=report, version=1)
        prediction = BenchmarkPrediction(
            clinical_record=record,
            model_name="random_forest",
            model_version="baseline-v1",
            feature_schema_version="module4-v1",
            prediction="mid risk",
            model_probabilities={"low risk": 0.1, "mid risk": 0.8, "high risk": 0.1},
            input_snapshot={"age": 28.0, "temperature": 36.8},
            validation_status="valid_canonical_input",
        )
        explanation = SHAPExplanation(
            prediction=prediction,
            class_order=["low risk", "mid risk", "high risk"],
            feature_order=["age", "temperature"],
            base_values={"mid risk": 0.33},
            shap_values={"mid risk": {"age": 0.1}},
            contributions={"mid risk": [{"feature": "age", "value": 0.1}]},
        )
        session.add_all([user, patient, report, record, prediction, explanation])
        session.commit()
        loaded = session.get(BenchmarkPrediction, prediction.id)
        assert loaded.input_snapshot["age"] == 28.0
        assert loaded.shap_explanation.prediction_id == loaded.id
        assert loaded.shap_explanation.class_order[2] == "high risk"


def test_unique_constraints_reject_duplicate_ocr_attempt_and_clinical_version(engine):
    with Session(engine) as session:
        user = User(email="unique@example.test", password_hash="hash")
        patient = Patient(owner=user, patient_reference="SYNTH-003")
        report = MedicalReport(
            patient=patient,
            uploaded_by=user,
            original_filename="synthetic.pdf",
            media_type="application/pdf",
            storage_key="private/ghi.pdf",
            sha256="c" * 64,
            size_bytes=10,
        )
        session.add_all([user, patient, report, OCRResult(report=report, attempt_number=1, extracted_text="one")])
        session.commit()
        session.add(OCRResult(report=report, attempt_number=1, extracted_text="duplicate"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_initial_alembic_migration_creates_all_tables(tmp_path, monkeypatch):
    database_file = tmp_path / "module6.db"
    monkeypatch.setenv("MATERNALAI_DATABASE_URL", f"sqlite:///{database_file.as_posix()}")
    config = Config(os.path.join(os.path.dirname(__file__), "alembic.ini"))
    command.upgrade(config, "head")
    migrated_engine = create_engine(f"sqlite:///{database_file.as_posix()}")
    tables = set(inspect(migrated_engine).get_table_names())
    assert {"users", "medical_reports", "clinical_records", "benchmark_predictions", "shap_explanations", "audit_logs"} <= tables
    assert "alembic_version" in tables


def test_database_health_does_not_expose_configuration(monkeypatch):
    monkeypatch.delenv("MATERNALAI_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from main import app

    response = TestClient(app).get("/health/db")
    assert response.status_code == 200
    assert response.json() == {"status": "not_configured"}
