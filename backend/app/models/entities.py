"""Initial Module 6 entities with explicit clinical-data lineage."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def new_id() -> str:
    return str(uuid4())


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(160))
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    roles: Mapped[list["Role"]] = relationship(secondary="user_roles", back_populates="users")
    patients: Mapped[list["Patient"]] = relationship(back_populates="owner")
    reports: Mapped[list["MedicalReport"]] = relationship(back_populates="uploaded_by")
    audit_logs: Mapped[list["AuditLog"]] = relationship(back_populates="actor")
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    lifecycle_events: Mapped[list["ClinicalRecordLifecycleEvent"]] = relationship(back_populates="actor")
    verification_events: Mapped[list["ClinicalValueVerificationEvent"]] = relationship(back_populates="actor")


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(255))
    users: Mapped[list[User]] = relationship(secondary="user_roles", back_populates="roles")
    permissions: Mapped[list["Permission"]] = relationship(secondary="role_permissions", back_populates="roles")


class Permission(Base):
    __tablename__ = "permissions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(255))
    roles: Mapped[list[Role]] = relationship(secondary="role_permissions", back_populates="permissions")


class UserRole(Base):
    __tablename__ = "user_roles"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class RolePermission(Base):
    __tablename__ = "role_permissions"
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    permission_id: Mapped[str] = mapped_column(ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True)


class Patient(TimestampMixin, Base):
    __tablename__ = "patients"
    __table_args__ = (UniqueConstraint("owner_user_id", "patient_reference", name="uq_patient_owner_reference"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    patient_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(160))
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    owner: Mapped[User] = relationship(back_populates="patients")
    reports: Mapped[list["MedicalReport"]] = relationship(back_populates="patient", cascade="all, delete-orphan")


class MedicalReport(TimestampMixin, Base):
    __tablename__ = "medical_reports"
    __table_args__ = (
        UniqueConstraint("storage_key", name="uq_medical_report_storage_key"),
        Index("ix_medical_reports_patient_created", "patient_id", "created_at"),
        CheckConstraint("size_bytes >= 0", name="ck_medical_report_size_nonnegative"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True)
    uploaded_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    media_type: Mapped[str] = mapped_column(String(100), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="uploaded")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    patient: Mapped[Patient] = relationship(back_populates="reports")
    uploaded_by: Mapped[User] = relationship(back_populates="reports")
    ocr_results: Mapped[list["OCRResult"]] = relationship(back_populates="report", cascade="all, delete-orphan")
    clinical_records: Mapped[list["ClinicalRecord"]] = relationship(back_populates="report", cascade="all, delete-orphan")


class OCRResult(Base):
    __tablename__ = "ocr_results"
    __table_args__ = (
        UniqueConstraint("report_id", "attempt_number", name="uq_ocr_report_attempt"),
        Index("ix_ocr_results_report_created", "report_id", "created_at"),
        CheckConstraint("attempt_number > 0", name="ck_ocr_attempt_positive"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    report_id: Mapped[str] = mapped_column(ForeignKey("medical_reports.id", ondelete="CASCADE"), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    engine_name: Mapped[str] = mapped_column(String(100), nullable=False, default="tesseract-pymupdf")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    extracted_text: Mapped[str] = mapped_column(Text, nullable=False)
    character_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page_count: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    report: Mapped[MedicalReport] = relationship(back_populates="ocr_results")
    clinical_records: Mapped[list["ClinicalRecord"]] = relationship(back_populates="source_ocr_result")


class ClinicalRecord(Base):
    __tablename__ = "clinical_records"
    __table_args__ = (
        UniqueConstraint("report_id", "version", name="uq_clinical_record_report_version"),
        Index("ix_clinical_records_report_version", "report_id", "version"),
        CheckConstraint("version > 0", name="ck_clinical_record_version_positive"),
        CheckConstraint("revision > 0", name="ck_clinical_record_revision_positive"),
        CheckConstraint("status IN ('draft', 'in_review', 'reviewed', 'finalized')", name="ck_clinical_record_status_valid"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    report_id: Mapped[str] = mapped_column(ForeignKey("medical_reports.id", ondelete="CASCADE"), nullable=False)
    source_ocr_result_id: Mapped[str | None] = mapped_column(ForeignKey("ocr_results.id", ondelete="SET NULL"))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    reviewed_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finalized_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    report: Mapped[MedicalReport] = relationship(back_populates="clinical_records")
    source_ocr_result: Mapped[OCRResult | None] = relationship(back_populates="clinical_records", foreign_keys=[source_ocr_result_id])
    values: Mapped[list["ClinicalValue"]] = relationship(back_populates="clinical_record", cascade="all, delete-orphan")
    predictions: Mapped[list["BenchmarkPrediction"]] = relationship(back_populates="clinical_record", cascade="all, delete-orphan")
    lifecycle_events: Mapped[list["ClinicalRecordLifecycleEvent"]] = relationship(back_populates="clinical_record", cascade="all, delete-orphan")


class ClinicalValue(Base):
    __tablename__ = "clinical_values"
    __table_args__ = (
        UniqueConstraint("clinical_record_id", "field_key", name="uq_clinical_value_record_field"),
        CheckConstraint("verification_status IN ('unverified', 'verified_original', 'corrected', 'verified_corrected', 'missing', 'verified_missing', 'invalid_or_unresolved')", name="ck_clinical_value_verification_status_valid"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    clinical_record_id: Mapped[str] = mapped_column(ForeignKey("clinical_records.id", ondelete="CASCADE"), nullable=False)
    field_key: Mapped[str] = mapped_column(String(100), nullable=False)
    label: Mapped[str] = mapped_column(String(160), nullable=False)
    original_value: Mapped[str | None] = mapped_column(Text)
    original_unit: Mapped[str | None] = mapped_column(String(64))
    reviewed_value: Mapped[str | None] = mapped_column(Text)
    reviewed_unit: Mapped[str | None] = mapped_column(String(64))
    canonical_numeric_value: Mapped[float | None] = mapped_column(Float)
    canonical_categorical_value: Mapped[int | None] = mapped_column(Integer)
    canonical_unit: Mapped[str | None] = mapped_column(String(64))
    source_text: Mapped[str | None] = mapped_column(Text)
    extraction_confidence: Mapped[str | None] = mapped_column(String(32))
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unverified")
    verified_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    clinical_record: Mapped[ClinicalRecord] = relationship(back_populates="values")
    correction_events: Mapped[list["CorrectionEvent"]] = relationship(back_populates="clinical_value", cascade="all, delete-orphan")
    verification_events: Mapped[list["ClinicalValueVerificationEvent"]] = relationship(back_populates="clinical_value", cascade="all, delete-orphan")


class CorrectionEvent(Base):
    __tablename__ = "correction_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    clinical_value_id: Mapped[str] = mapped_column(ForeignKey("clinical_values.id", ondelete="CASCADE"), nullable=False, index=True)
    corrected_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    previous_value: Mapped[str | None] = mapped_column(Text)
    previous_unit: Mapped[str | None] = mapped_column(String(64))
    new_value: Mapped[str | None] = mapped_column(Text)
    new_unit: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    clinical_value: Mapped[ClinicalValue] = relationship(back_populates="correction_events")


class ClinicalRecordLifecycleEvent(Base):
    __tablename__ = "clinical_record_lifecycle_events"
    __table_args__ = (
        Index("ix_clinical_record_lifecycle_record_created", "clinical_record_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    clinical_record_id: Mapped[str] = mapped_column(ForeignKey("clinical_records.id", ondelete="CASCADE"), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_status: Mapped[str | None] = mapped_column(String(32))
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    clinical_record: Mapped[ClinicalRecord] = relationship(back_populates="lifecycle_events")
    actor: Mapped[User] = relationship(back_populates="lifecycle_events")


class ClinicalValueVerificationEvent(Base):
    __tablename__ = "clinical_value_verification_events"
    __table_args__ = (
        Index("ix_clinical_value_verification_value_created", "clinical_value_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    clinical_value_id: Mapped[str] = mapped_column(ForeignKey("clinical_values.id", ondelete="CASCADE"), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    previous_status: Mapped[str | None] = mapped_column(String(32))
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    clinical_value: Mapped[ClinicalValue] = relationship(back_populates="verification_events")
    actor: Mapped[User] = relationship(back_populates="verification_events")


class BenchmarkPrediction(Base):
    __tablename__ = "benchmark_predictions"
    __table_args__ = (Index("ix_predictions_record_created", "clinical_record_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    clinical_record_id: Mapped[str] = mapped_column(ForeignKey("clinical_records.id", ondelete="CASCADE"), nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    model_version: Mapped[str] = mapped_column(String(120), nullable=False)
    feature_schema_version: Mapped[str] = mapped_column(String(120), nullable=False)
    prediction: Mapped[str] = mapped_column(String(32), nullable=False)
    model_probabilities: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    clinical_record: Mapped[ClinicalRecord] = relationship(back_populates="predictions")
    shap_explanation: Mapped["SHAPExplanation | None"] = relationship(back_populates="prediction", uselist=False, cascade="all, delete-orphan")


class SHAPExplanation(Base):
    __tablename__ = "shap_explanations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    prediction_id: Mapped[str] = mapped_column(ForeignKey("benchmark_predictions.id", ondelete="CASCADE"), unique=True, nullable=False)
    class_order: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    feature_order: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    base_values: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    shap_values: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    contributions: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    prediction: Mapped[BenchmarkPrediction] = relationship(back_populates="shap_explanation")


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_refresh_token_hash"),
        Index("ix_refresh_tokens_user_active", "user_id", "revoked_at", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    family_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user: Mapped[User] = relationship(back_populates="refresh_tokens")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_actor_created", "actor_user_id", "created_at"), Index("ix_audit_logs_entity", "entity_type", "entity_id"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(36))
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    request_id: Mapped[str | None] = mapped_column(String(100), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    actor: Mapped[User | None] = relationship(back_populates="audit_logs")
