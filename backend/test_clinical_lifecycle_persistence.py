import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import (
    ClinicalRecord,
    ClinicalRecordLifecycleEvent,
    ClinicalValue,
    ClinicalValueVerificationEvent,
    MedicalReport,
    Patient,
    User,
)


@pytest.fixture
def engine():
    selected = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(selected)
    yield selected
    selected.dispose()


def make_record(session: Session):
    user = User(email="lifecycle@example.test", password_hash="synthetic")
    patient = Patient(owner=user, patient_reference="LIFECYCLE-001")
    report = MedicalReport(
        patient=patient,
        uploaded_by=user,
        original_filename="synthetic.pdf",
        media_type="application/pdf",
        storage_key="private/lifecycle.pdf",
        sha256="a" * 64,
        size_bytes=10,
    )
    record = ClinicalRecord(report=report, version=1)
    value = ClinicalValue(
        clinical_record=record,
        field_key="age",
        label="Age",
        original_value="28",
        original_unit="years",
        canonical_numeric_value=28,
        canonical_unit="years",
        source_text="Age: 28 years",
        extraction_confidence="rule_match",
    )
    session.add_all([user, patient, report, record, value])
    session.commit()
    return user, record, value


def test_lifecycle_defaults_and_attribution_fields(engine):
    with Session(engine) as session:
        user, record, value = make_record(session)
        assert record.status == "draft"
        assert record.revision == 1
        assert record.finalized_by_user_id is None
        assert record.finalized_at is None
        assert record.updated_at is not None
        assert value.verification_status == "unverified"
        assert value.verified_by_user_id is None
        assert value.verified_at is None

        record.status = "finalized"
        record.finalized_by_user_id = user.id
        lifecycle = ClinicalRecordLifecycleEvent(
            clinical_record_id=record.id,
            actor_user_id=user.id,
            action="finalize",
            previous_status="reviewed",
            new_status="finalized",
        )
        value.verification_status = "verified_original"
        value.verified_by_user_id = user.id
        verification = ClinicalValueVerificationEvent(
            clinical_value_id=value.id,
            actor_user_id=user.id,
            previous_status="unverified",
            new_status="verified_original",
        )
        session.add_all([lifecycle, verification])
        session.commit()

        assert session.scalar(select(ClinicalRecordLifecycleEvent).where(ClinicalRecordLifecycleEvent.id == lifecycle.id)) is not None
        assert session.scalar(select(ClinicalValueVerificationEvent).where(ClinicalValueVerificationEvent.id == verification.id)) is not None
        assert record.finalized_by_user_id == user.id
        assert value.verified_by_user_id == user.id


@pytest.mark.parametrize("status", ["uploaded", "processing", "completed", "archived", "unknown"])
def test_invalid_clinical_record_status_rejected(engine, status):
    with Session(engine) as session:
        _, record, _ = make_record(session)
        record.status = status
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


@pytest.mark.parametrize("verification_status", ["verified", "accepted", "unknown"])
def test_invalid_clinical_value_verification_status_rejected(engine, verification_status):
    with Session(engine) as session:
        _, _, value = make_record(session)
        value.verification_status = verification_status
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_all_approved_statuses_are_persistable(engine):
    statuses = ("draft", "in_review", "reviewed", "finalized")
    verification_statuses = (
        "unverified", "verified_original", "corrected", "verified_corrected",
        "missing", "verified_missing", "invalid_or_unresolved",
    )
    with Session(engine) as session:
        _, record, value = make_record(session)
        for status in statuses:
            record.status = status
        for verification_status in verification_statuses:
            value.verification_status = verification_status
        session.commit()
        assert record.status == "finalized"
        assert value.verification_status == "invalid_or_unresolved"


def test_event_foreign_keys_and_relationships_are_integrated(engine):
    with Session(engine) as session:
        user, record, value = make_record(session)
        lifecycle = ClinicalRecordLifecycleEvent(
            clinical_record=record,
            actor=user,
            action="start_review",
            previous_status="draft",
            new_status="in_review",
        )
        verification = ClinicalValueVerificationEvent(
            clinical_value=value,
            actor=user,
            previous_status="unverified",
            new_status="verified_original",
        )
        session.add_all([lifecycle, verification])
        session.commit()
        loaded_record = session.get(ClinicalRecord, record.id)
        loaded_value = session.get(ClinicalValue, value.id)
        assert loaded_record.lifecycle_events[0].actor_user_id == user.id
        assert loaded_value.verification_events[0].actor_user_id == user.id


def test_transaction_rollback_removes_new_lifecycle_rows(engine):
    with Session(engine) as session:
        user, record, value = make_record(session)
        lifecycle = ClinicalRecordLifecycleEvent(
            clinical_record=record,
            actor=user,
            action="start_review",
            previous_status="draft",
            new_status="in_review",
        )
        verification = ClinicalValueVerificationEvent(
            clinical_value=value,
            actor=user,
            previous_status="unverified",
            new_status="verified_original",
        )
        session.add_all([lifecycle, verification])
        session.flush()
        lifecycle_id, verification_id = lifecycle.id, verification.id
        session.rollback()
        assert session.get(ClinicalRecordLifecycleEvent, lifecycle_id) is None
        assert session.get(ClinicalValueVerificationEvent, verification_id) is None


def test_migration_upgrade_and_downgrade_isolated_sqlite(tmp_path, monkeypatch):
    database_file = tmp_path / "lifecycle.db"
    monkeypatch.setenv("MATERNALAI_DATABASE_URL", f"sqlite:///{database_file.as_posix()}")
    config = Config(os.path.join(os.path.dirname(__file__), "alembic.ini"))
    command.upgrade(config, "head")
    migrated_engine = create_engine(f"sqlite:///{database_file.as_posix()}")
    try:
        inspector = inspect(migrated_engine)
        assert {"clinical_record_lifecycle_events", "clinical_value_verification_events"} <= set(inspector.get_table_names())
        record_columns = {column["name"] for column in inspector.get_columns("clinical_records")}
        value_columns = {column["name"] for column in inspector.get_columns("clinical_values")}
        assert {"finalized_by_user_id", "finalized_at", "updated_at", "revision"} <= record_columns
        assert {"verified_by_user_id", "verified_at"} <= value_columns
    finally:
        migrated_engine.dispose()
    command.downgrade(config, "d5d525d02ad2")
    downgraded_engine = create_engine(f"sqlite:///{database_file.as_posix()}")
    try:
        tables = set(inspect(downgraded_engine).get_table_names())
        assert "clinical_record_lifecycle_events" not in tables
        assert "clinical_value_verification_events" not in tables
    finally:
        downgraded_engine.dispose()
