"""Remove only the synthetic records and private files created by one E2E run."""

import os
from pathlib import Path

from sqlalchemy import delete, or_, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.db.config import create_database_engine
from app.models import (
    AuditLog,
    BenchmarkPrediction,
    ClinicalRecord,
    ClinicalRecordLifecycleEvent,
    ClinicalValue,
    ClinicalValueVerificationEvent,
    CorrectionEvent,
    MedicalReport,
    OCRResult,
    Patient,
    RefreshToken,
    SHAPExplanation,
    User,
    UserRole,
)


def main() -> None:
    prefix = os.environ.get("E2E_PREFIX")
    raw_url = os.environ.get("MATERNALAI_DATABASE_URL")
    storage_text = os.environ.get("MATERNALAI_REPORT_STORAGE_DIR")
    if not prefix or not raw_url or not storage_text:
        raise RuntimeError("E2E cleanup scope is incomplete.")
    url = make_url(raw_url)
    if url.get_backend_name() != "postgresql" or url.database != "maternalai_test_phase5d4d2":
        raise RuntimeError("E2E cleanup refused a non-disposable database.")
    engine = create_database_engine(raw_url)
    report_rows = []
    try:
        with Session(engine) as session:
            user_ids = list(
                session.scalars(select(User.id).where(User.email.like(prefix + "-%@example.test")))
            )
            patient_ids = (
                list(session.scalars(select(Patient.id).where(Patient.owner_user_id.in_(user_ids))))
                if user_ids else []
            )
            report_rows = (
                list(session.execute(select(MedicalReport.id, MedicalReport.storage_key).where(
                    MedicalReport.patient_id.in_(patient_ids)
                ))) if patient_ids else []
            )
            report_ids = [row.id for row in report_rows]
            record_ids = (
                list(session.scalars(select(ClinicalRecord.id).where(ClinicalRecord.report_id.in_(report_ids))))
                if report_ids else []
            )
            value_ids = (
                list(session.scalars(select(ClinicalValue.id).where(ClinicalValue.clinical_record_id.in_(record_ids))))
                if record_ids else []
            )
            prediction_ids = (
                list(session.scalars(select(BenchmarkPrediction.id).where(
                    BenchmarkPrediction.clinical_record_id.in_(record_ids)
                ))) if record_ids else []
            )
            entity_ids = set(user_ids + patient_ids + report_ids + record_ids + value_ids + prediction_ids)
            audit_filters = []
            if user_ids:
                audit_filters.append(AuditLog.actor_user_id.in_(user_ids))
            if entity_ids:
                audit_filters.append(AuditLog.entity_id.in_(entity_ids))
            if audit_filters:
                session.execute(delete(AuditLog).where(or_(*audit_filters)))
            if prediction_ids:
                session.execute(delete(SHAPExplanation).where(SHAPExplanation.prediction_id.in_(prediction_ids)))
                session.execute(delete(BenchmarkPrediction).where(BenchmarkPrediction.id.in_(prediction_ids)))
            if value_ids:
                session.execute(delete(ClinicalValueVerificationEvent).where(
                    ClinicalValueVerificationEvent.clinical_value_id.in_(value_ids)
                ))
                session.execute(delete(CorrectionEvent).where(CorrectionEvent.clinical_value_id.in_(value_ids)))
            if record_ids:
                session.execute(delete(ClinicalRecordLifecycleEvent).where(
                    ClinicalRecordLifecycleEvent.clinical_record_id.in_(record_ids)
                ))
                session.execute(delete(ClinicalValue).where(ClinicalValue.clinical_record_id.in_(record_ids)))
                session.execute(delete(ClinicalRecord).where(ClinicalRecord.id.in_(record_ids)))
            if report_ids:
                session.execute(delete(OCRResult).where(OCRResult.report_id.in_(report_ids)))
                session.execute(delete(MedicalReport).where(MedicalReport.id.in_(report_ids)))
            if patient_ids:
                session.execute(delete(Patient).where(Patient.id.in_(patient_ids)))
            if user_ids:
                session.execute(delete(RefreshToken).where(RefreshToken.user_id.in_(user_ids)))
                session.execute(delete(UserRole).where(UserRole.user_id.in_(user_ids)))
                session.execute(delete(User).where(User.id.in_(user_ids)))
            session.commit()
            if session.scalar(select(User.id).where(User.email.like(prefix + "-%@example.test")).limit(1)):
                raise RuntimeError("Synthetic user rows remain after cleanup.")

        root = Path(storage_text).resolve()
        for row in report_rows:
            target = (root / row.storage_key).resolve()
            if root not in target.parents:
                raise RuntimeError("Stored file key failed the cleanup containment check.")
            target.unlink(missing_ok=True)
        print("PASS synthetic PostgreSQL accounts, patients, reports, OCR, clinical records, predictions and audits removed")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
