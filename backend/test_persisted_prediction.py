"""Synthetic persisted benchmark prediction tests."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.models import AuditLog, BenchmarkPrediction, ClinicalRecord, ClinicalValue, SHAPExplanation
from app.services.persisted_prediction_service import (
    PredictionError, create_prediction, prediction_eligibility,
)
from app.services.report_service import archive_report
from test_benchmark_inference import write_model
from test_clinical_record_api import (  # noqa: F401
    clinical_record_api, setup_record, client_for, clear_overrides,
)


def finalized_fixture(context):
    session, _, users, _ = context
    report, ocr = setup_record(context)
    record = ClinicalRecord(report_id=report.id, source_ocr_result_id=ocr.id, version=1,
                            status="finalized", reviewed_by_user_id=users["owner"].id,
                            reviewed_at=datetime.now(timezone.utc), finalized_by_user_id=users["owner"].id,
                            finalized_at=datetime.now(timezone.utc))
    session.add(record)
    session.flush()
    data = {
        "age": (28, "years"), "temperature": (37, "°C"), "pulse": (80, "beats/min"),
        "blood_pressure": (120, "mmHg"), "bmi": (24, "kg/m²"),
        "hba1c": (5.9, "%"), "fasting_blood_glucose": (104.4, "mg/dL"),
    }
    fields = {}
    for key, (number, unit) in data.items():
        original = "120/70" if key == "blood_pressure" else str(number)
        value = ClinicalValue(clinical_record_id=record.id, field_key=key, label=key,
                              original_value=original, original_unit=unit,
                              canonical_numeric_value=number, canonical_unit=unit,
                              verification_status="verified_original", verified_by_user_id=users["owner"].id,
                              verified_at=datetime.now(timezone.utc))
        session.add(value)
        fields[key] = value
    session.commit()
    return report, record, fields


def test_eligibility_and_missing_features(clinical_record_api):
    session, _, users, _ = clinical_record_api
    _, record, fields = finalized_fixture(clinical_record_api)
    result = prediction_eligibility(session, record_id=record.id, user=users["owner"])
    assert result["eligible"] and not result["missing_features"]
    fields["bmi"].verification_status = "verified_missing"
    fields["bmi"].canonical_numeric_value = None
    fields["hba1c"].verification_status = "verified_missing"
    fields["hba1c"].canonical_numeric_value = None
    session.commit()
    result = prediction_eligibility(session, record_id=record.id, user=users["owner"])
    assert not result["eligible"] and result["missing_features"] == ["bmi", "hba1c"]
    with pytest.raises(PredictionError):
        create_prediction(session, record_id=record.id, user=users["owner"])
    assert session.scalar(select(BenchmarkPrediction.id).where(BenchmarkPrediction.clinical_record_id == record.id)) is None


def test_persisted_prediction_and_shap_api(clinical_record_api, tmp_path, monkeypatch):
    context = clinical_record_api
    session, _, users, _ = context
    report, record, fields = finalized_fixture(context)
    model_path = write_model(tmp_path)
    monkeypatch.setenv("MATERNALAI_MODEL_PATH", str(model_path))
    app, client = client_for(context, "owner")
    try:
        eligibility = client.get(f"/api/clinical-records/{record.id}/prediction-eligibility")
        assert eligibility.status_code == 200 and eligibility.json()["eligible"]
        made = client.post(f"/api/clinical-records/{record.id}/predictions", json={})
        assert made.status_code == 201, made.text
        data = made.json()
        assert data["input_snapshot"]["feature_order"] == [
            "age", "temperature", "pulse", "systolic_blood_pressure", "diastolic_blood_pressure",
            "bmi", "hba1c", "fasting_blood_glucose",
        ]
        assert data["input_snapshot"]["features"]["diastolic_blood_pressure"] == 70
        assert data["prediction"] in {"low risk", "mid risk", "high risk"}
        assert sum(data["model_probabilities"].values()) == pytest.approx(1)
        assert "clinical" in data["disclaimer"]
        persisted = session.get(BenchmarkPrediction, data["id"])
        assert persisted is not None and persisted.model_version.startswith("sha256:")
        explanation = session.scalar(select(SHAPExplanation).where(SHAPExplanation.prediction_id == data["id"]))
        assert explanation is not None
        assert explanation.class_order == ["low risk", "mid risk", "high risk"]
        for label, probability in data["model_probabilities"].items():
            assert explanation.base_values[label] + sum(explanation.shap_values[label].values()) == pytest.approx(probability, abs=1e-5)
        detail = client.get(f"/api/predictions/{data['id']}")
        shap = client.get(f"/api/predictions/{data['id']}/explanation")
        history = client.get(f"/api/clinical-records/{record.id}/predictions")
        assert detail.status_code == shap.status_code == history.status_code == 200
        assert history.json()["predictions"][0]["id"] == data["id"]
        assert shap.json()["class_order"] == explanation.class_order
        duplicate = client.post(f"/api/clinical-records/{record.id}/predictions", json={})
        assert duplicate.status_code == 409
        audit = session.scalar(select(AuditLog).where(AuditLog.action == "benchmark_prediction.create"))
        assert audit is not None and set(audit.metadata_json) == {"clinical_record_id", "report_id", "model_version"}
        assert "storage_key" not in made.text and "source_text" not in made.text
        for role, expected in (("admin", 200), ("reviewer", 403), ("other", 404)):
            app, role_client = client_for(context, role)
            assert role_client.get(f"/api/clinical-records/{record.id}/predictions").status_code == expected
            assert role_client.get(f"/api/predictions/{data['id']}").status_code == expected
            assert role_client.get(f"/api/predictions/{data['id']}/explanation").status_code == expected
    finally:
        clear_overrides(app)


def test_status_roles_archive_and_safe_artifact_error(clinical_record_api, monkeypatch, tmp_path):
    context = clinical_record_api
    session, _, users, _ = context
    report, record, _ = finalized_fixture(context)
    app, client = client_for(context, "owner")
    try:
        record.status = "reviewed"
        session.commit()
        reviewed = client.post(f"/api/clinical-records/{record.id}/predictions", json={})
        assert reviewed.status_code == 422
        record.status = "draft"
        session.commit()
        assert client.post(f"/api/clinical-records/{record.id}/predictions", json={}).status_code == 422
        record.status = "finalized"
        session.commit()
        monkeypatch.setenv("MATERNALAI_MODEL_PATH", str(tmp_path / "missing-approved-model.joblib"))
        unavailable = client.post(f"/api/clinical-records/{record.id}/predictions", json={})
        assert unavailable.status_code == 503 and "path" not in unavailable.text.lower()
        for role, expected in (("admin", 403), ("reviewer", 403), ("other", 404)):
            app, client = client_for(context, role)
            assert client.post(f"/api/clinical-records/{record.id}/predictions", json={}).status_code == expected
        app, client = client_for(context, "admin")
        assert client.get(f"/api/clinical-records/{record.id}/prediction-eligibility").status_code == 200
        app, client = client_for(context, "owner")
        archive_report(session, user=users["owner"], report_id=report.id)
        session.commit()
        assert client.get(f"/api/clinical-records/{record.id}/prediction-eligibility").status_code == 404
        assert client.post(f"/api/clinical-records/{record.id}/predictions", json={}).status_code == 404
    finally:
        clear_overrides(app)


def test_invalid_units_bp_and_rollback(clinical_record_api, tmp_path, monkeypatch):
    context = clinical_record_api
    session, _, users, _ = context
    _, record, fields = finalized_fixture(context)
    fields["temperature"].canonical_unit = "ambiguous"
    session.commit()
    result = prediction_eligibility(session, record_id=record.id, user=users["owner"])
    assert not result["eligible"] and result["invalid_features"] == ["temperature"]
    fields["temperature"].canonical_unit = "°C"
    fields["blood_pressure"].original_value = "70/120"
    fields["blood_pressure"].canonical_numeric_value = 70
    session.commit()
    result = prediction_eligibility(session, record_id=record.id, user=users["owner"])
    assert not result["eligible"] and set(result["invalid_features"]) == {
        "systolic_blood_pressure", "diastolic_blood_pressure"}
    fields["blood_pressure"].original_value = "120/70"
    fields["blood_pressure"].canonical_numeric_value = 120
    session.commit()
    monkeypatch.setenv("MATERNALAI_MODEL_PATH", str(write_model(tmp_path)))
    created = create_prediction(session, record_id=record.id, user=users["owner"])
    prediction_id = created.id
    session.rollback()
    session.expire_all()
    assert session.get(BenchmarkPrediction, prediction_id) is None
    assert session.scalar(select(SHAPExplanation.prediction_id).where(SHAPExplanation.prediction_id == prediction_id)) is None


def test_persistence_failure_rolls_back_partial_prediction(clinical_record_api, tmp_path, monkeypatch):
    import app.services.persisted_prediction_service as service
    from sqlalchemy.exc import SQLAlchemyError

    context = clinical_record_api
    session, _, users, _ = context
    _, record, _ = finalized_fixture(context)
    monkeypatch.setenv("MATERNALAI_MODEL_PATH", str(write_model(tmp_path)))
    def fail_audit(*args, **kwargs):
        raise SQLAlchemyError("synthetic audit persistence failure")
    monkeypatch.setattr(service, "record_audit_event", fail_audit)
    with pytest.raises(service.PredictionPersistenceError):
        service.create_prediction(session, record_id=record.id, user=users["owner"])
    session.rollback()
    with session.bind.connect() as connection:
        assert connection.scalar(select(BenchmarkPrediction.id).where(
            BenchmarkPrediction.clinical_record_id == record.id)) is None
        assert connection.scalar(select(AuditLog.id).where(AuditLog.action == "benchmark_prediction.create")) is None
