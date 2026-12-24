"""Ownership-aware patient management routes."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.dependencies import current_user
from app.db.session import get_request_db_session
from app.models import Patient, User
from app.schemas.patient import PatientCreateRequest, PatientListResponse, PatientResponse, PatientUpdateRequest
from app.services.audit_service import record_audit_event


router = APIRouter(prefix="/api/patients", tags=["patients"])


def _roles(user: User) -> set[str]:
    return {role.name for role in user.roles}


def _can_manage(user: User, patient: Patient | None = None) -> bool:
    roles = _roles(user)
    if "administrator" in roles:
        return True
    return "clinician" in roles and (patient is None or patient.owner_user_id == user.id)


def _accessible_query(user: User):
    if "administrator" in _roles(user):
        return select(Patient)
    return select(Patient).where(Patient.owner_user_id == user.id)


def _get_accessible_patient(session: Session, user: User, patient_id: str) -> Patient:
    patient = session.scalar(_accessible_query(user).where(Patient.id == patient_id))
    if patient is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found.")
    return patient


@router.post("", response_model=PatientResponse, status_code=status.HTTP_201_CREATED)
def create_patient(
    request: PatientCreateRequest,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> PatientResponse:
    if not _can_manage(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions.")
    patient = Patient(
        owner_user_id=user.id,
        patient_reference=request.patient_reference,
        display_name=request.display_name,
    )
    session.add(patient)
    try:
        session.flush()
        record_audit_event(session, actor_user_id=user.id, action="patient.create", entity_type="patient", entity_id=patient.id)
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Patient reference already exists for this owner.") from exc
    session.refresh(patient)
    return patient


@router.get("", response_model=PatientListResponse)
def list_patients(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = Query(default=None, min_length=1, max_length=128),
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> PatientListResponse:
    query = _accessible_query(user).where(Patient.is_active.is_(True))
    if search:
        query = query.where(Patient.patient_reference.ilike(f"%{search.strip()}%"))
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    patients = session.scalars(query.order_by(Patient.created_at.desc()).offset(offset).limit(limit)).all()
    return PatientListResponse(patients=patients, total=total, limit=limit, offset=offset)


@router.get("/{patient_id}", response_model=PatientResponse)
def get_patient(
    patient_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> PatientResponse:
    return _get_accessible_patient(session, user, patient_id)


@router.patch("/{patient_id}", response_model=PatientResponse)
def update_patient(
    patient_id: str,
    request: PatientUpdateRequest,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> PatientResponse:
    patient = _get_accessible_patient(session, user, patient_id)
    if not _can_manage(user, patient):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions.")
    changes = request.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(patient, field, value)
    try:
        session.flush()
        record_audit_event(
            session,
            actor_user_id=user.id,
            action="patient.update",
            entity_type="patient",
            entity_id=patient.id,
            metadata={"fields": sorted(changes)},
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Patient reference already exists for this owner.") from exc
    session.refresh(patient)
    return patient


@router.delete("/{patient_id}", response_model=PatientResponse)
def archive_patient(
    patient_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_request_db_session),
) -> PatientResponse:
    patient = _get_accessible_patient(session, user, patient_id)
    if not _can_manage(user, patient):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions.")
    patient.is_active = False
    record_audit_event(session, actor_user_id=user.id, action="patient.archive", entity_type="patient", entity_id=patient.id)
    session.commit()
    session.refresh(patient)
    return patient
