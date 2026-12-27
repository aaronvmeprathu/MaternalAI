"""Benchmark inference from finalized, verified persisted clinical values."""

from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import BenchmarkPrediction, ClinicalRecord, ClinicalValue, MedicalReport, SHAPExplanation, User
from app.services.audit_service import record_audit_event
from app.services.benchmark_inference_service import (
    CANONICAL_UNITS, DISCLAIMER, MODEL_FEATURES, PROJECT_CLASSES,
    BenchmarkArtifactError, BenchmarkInferenceError, configured_model_path,
    RANGES, UNIT_ALIASES, explain_benchmark, validate_canonical_features,
)
from app.services.clinical_lifecycle_service import LifecycleForbidden, LifecycleNotFound, locked_record
from app.services.report_service import get_report


class PredictionError(ValueError):
    status_code = 422


class PredictionNotFound(PredictionError):
    status_code = 404


class PredictionForbidden(PredictionError):
    status_code = 403


class PredictionConflict(PredictionError):
    status_code = 409


class PredictionUnavailable(RuntimeError):
    status_code = 503


class PredictionPersistenceError(RuntimeError):
    status_code = 500


def _authorized_record(session: Session, *, record_id: str, user: User) -> ClinicalRecord:
    with session.no_autoflush:
        record = session.scalar(select(ClinicalRecord).where(ClinicalRecord.id == record_id))
        if record is None:
            raise PredictionNotFound("Clinical record not found.")
        get_report(session, user=user, report_id=record.report_id)
        return record


def _feature_values(session: Session, record_id: str) -> dict[str, ClinicalValue]:
    with session.no_autoflush:
        return {v.field_key: v for v in session.scalars(select(ClinicalValue).where(
            ClinicalValue.clinical_record_id == record_id)).all()}


def _prepare(record: ClinicalRecord, fields: dict[str, ClinicalValue]) -> dict:
    missing, invalid = [], []
    features, units, provenance = {}, {}, {}
    for key in MODEL_FEATURES:
        field = fields.get(key)
        source_key = key
        if field is None and key in {"systolic_blood_pressure", "diastolic_blood_pressure"}:
            field = fields.get("blood_pressure")
            source_key = "blood_pressure"
        if field is None or field.verification_status == "verified_missing":
            missing.append(key)
            continue
        if field.verification_status not in {"verified_original", "verified_corrected"}:
            invalid.append(key)
            continue
        if field.verified_by_user_id is None or field.verified_at is None:
            invalid.append(key)
            continue
        value = field.canonical_numeric_value
        if source_key == "blood_pressure":
            # The existing clinical schema stores BP as one verified field.
            # Parse its exact reviewed/original pair and cross-check its
            # canonical systolic value; never infer a missing diastolic value.
            text_value = field.reviewed_value if field.verification_status == "verified_corrected" else field.original_value
            pair = re.fullmatch(r"\s*(\d{2,3})\s*/\s*(\d{2,3})\s*", text_value or "")
            if pair is None or field.canonical_numeric_value is None or float(pair.group(1)) != field.canonical_numeric_value:
                invalid.append(key)
                continue
            value = float(pair.group(1 if key == "systolic_blood_pressure" else 2))
        if value is None or not math.isfinite(value):
            invalid.append(key)
            continue
        features[key] = float(value)
        units[key] = field.canonical_unit
        provenance[key] = {"clinical_value_id": field.id, "field_key": source_key,
                           "verification_status": field.verification_status}
        unit_token = str(field.canonical_unit).strip().lower()
        lower, upper = RANGES[key]
        if unit_token not in UNIT_ALIASES[key] or not lower <= float(value) <= upper:
            invalid.append(key)
    if all(key in features for key in ("systolic_blood_pressure", "diastolic_blood_pressure")) and (
        features["systolic_blood_pressure"] <= features["diastolic_blood_pressure"]
    ):
        invalid.extend(("systolic_blood_pressure", "diastolic_blood_pressure"))
    if not missing and not invalid:
        try:
            features = validate_canonical_features(features, units)
        except BenchmarkInferenceError:
            invalid = list(MODEL_FEATURES)
    reasons = []
    if record.status != "finalized":
        reasons.append("Clinical record must be finalized.")
    if missing:
        reasons.append("Required verified clinical features are missing.")
    if invalid:
        reasons.append("Required clinical features are invalid or unverified.")
    return {"eligible": not reasons, "missing_features": sorted(set(missing)),
            "invalid_features": sorted(set(invalid)), "reasons": reasons,
            "features": features, "units": units, "provenance": provenance}


def prediction_eligibility(session: Session, *, record_id: str, user: User) -> dict:
    record = _authorized_record(session, record_id=record_id, user=user)
    prepared = _prepare(record, _feature_values(session, record.id))
    return {key: prepared[key] for key in ("eligible", "missing_features", "invalid_features", "reasons")}


def _artifact_version(path: Path) -> tuple[str, str]:
    try:
        model_digest = hashlib.sha256(path.read_bytes()).hexdigest()
        schema_digest = hashlib.sha256((path.parent / "feature_schema.json").read_bytes()).hexdigest()
    except OSError as exc:
        raise PredictionUnavailable("The benchmark model is unavailable.") from exc
    return "sha256:" + model_digest, "sha256:" + schema_digest


def _validate_explanation(result: dict) -> None:
    if result.get("feature_order") != list(MODEL_FEATURES):
        raise PredictionUnavailable("The benchmark explanation is incompatible.")
    if set(result.get("model_probabilities", {})) != set(PROJECT_CLASSES):
        raise PredictionUnavailable("The benchmark class mapping is incompatible.")
    if set(result.get("base_values", {})) != set(PROJECT_CLASSES) or set(result.get("shap_values", {})) != set(PROJECT_CLASSES):
        raise PredictionUnavailable("The benchmark explanation classes are incompatible.")
    for label in PROJECT_CLASSES:
        probability = result["model_probabilities"][label]
        baseline = result["base_values"][label]
        contributions = result["shap_values"][label]
        if set(contributions) != set(MODEL_FEATURES):
            raise PredictionUnavailable("The benchmark explanation features are incompatible.")
        numbers = [probability, baseline, *contributions.values()]
        if any(not isinstance(number, (int, float)) or not math.isfinite(number) for number in numbers):
            raise PredictionUnavailable("The benchmark explanation contains an invalid value.")
        if abs(float(baseline) + sum(contributions.values()) - probability) > 1e-5:
            raise PredictionUnavailable("The benchmark explanation failed its consistency check.")
    if result.get("prediction") not in PROJECT_CLASSES:
        raise PredictionUnavailable("The benchmark prediction class is incompatible.")


def create_prediction(session: Session, *, record_id: str, user: User) -> BenchmarkPrediction:
    # Report -> record locking matches correction and finalization. PostgreSQL
    # serializes same-record requests before the duplicate lookup.
    try:
        report, record = locked_record(session, record_id=record_id, user=user, mutate=True)
    except LifecycleNotFound as exc:
        raise PredictionNotFound("Clinical record not found.") from exc
    except LifecycleForbidden as exc:
        raise PredictionForbidden("Only the owning clinician may generate benchmark predictions.") from exc
    prepared = _prepare(record, _feature_values(session, record.id))
    if not prepared["eligible"]:
        raise PredictionError("The finalized record is not eligible for benchmark prediction.")
    try:
        path = configured_model_path()
        version, schema_version = _artifact_version(path)
        existing = session.scalar(select(BenchmarkPrediction.id).where(
            BenchmarkPrediction.clinical_record_id == record.id,
            BenchmarkPrediction.model_version == version,
        ).limit(1))
        if existing is not None:
            raise PredictionConflict("A benchmark prediction already exists for this record and model version.")
        result = explain_benchmark(prepared["features"], prepared["units"], path)
        _validate_explanation(result)
    except PredictionError:
        raise
    except (BenchmarkArtifactError, BenchmarkInferenceError, ValueError, OSError) as exc:
        raise PredictionUnavailable("The benchmark model or explanation is unavailable.") from exc
    prediction = BenchmarkPrediction(
        clinical_record_id=record.id, created_by_user_id=user.id,
        model_name="random_forest", model_version=version,
        feature_schema_version=schema_version, prediction=result["prediction"],
        model_probabilities=result["model_probabilities"],
        input_snapshot={"feature_order": list(MODEL_FEATURES), "features": prepared["features"],
                        "units": prepared["units"], "provenance": prepared["provenance"],
                        "clinical_record_revision": record.revision},
        validation_status="valid_canonical_input",
    )
    session.add(prediction)
    try:
        session.flush([prediction])
        explanation = SHAPExplanation(
            prediction_id=prediction.id, class_order=list(PROJECT_CLASSES),
            feature_order=list(MODEL_FEATURES), base_values=result["base_values"],
            shap_values=result["shap_values"], contributions=result["contributions_for_prediction"],
        )
        audit = record_audit_event(session, actor_user_id=user.id, action="benchmark_prediction.create",
                                   entity_type="benchmark_prediction", entity_id=prediction.id,
                                   metadata={"clinical_record_id": record.id, "report_id": report.id,
                                             "model_version": version})
        session.add(explanation)
        session.flush([explanation, audit])
    except SQLAlchemyError as exc:
        raise PredictionPersistenceError("The benchmark prediction could not be persisted safely.") from exc
    return prediction


def list_predictions(session: Session, *, record_id: str, user: User) -> list[BenchmarkPrediction]:
    _authorized_record(session, record_id=record_id, user=user)
    return list(session.scalars(select(BenchmarkPrediction).where(
        BenchmarkPrediction.clinical_record_id == record_id
    ).order_by(BenchmarkPrediction.created_at.desc(), BenchmarkPrediction.id.desc())).all())


def get_prediction(session: Session, *, prediction_id: str, user: User) -> BenchmarkPrediction:
    with session.no_autoflush:
        prediction = session.get(BenchmarkPrediction, prediction_id)
        if prediction is None:
            raise PredictionNotFound("Benchmark prediction not found.")
        _authorized_record(session, record_id=prediction.clinical_record_id, user=user)
        return prediction
