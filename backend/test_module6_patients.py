import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import Session

from app.auth.service import set_user_roles
from app.db.base import Base
from app.db.session import get_request_db_session
from app.models import AuditLog, Role, User


@pytest.fixture()
def patient_client(monkeypatch):
    monkeypatch.setenv("MATERNALAI_JWT_SECRET", "test-secret-that-is-longer-than-thirty-two-characters")
    engine = create_engine("sqlite:///:memory:", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    from main import app

    def override_session():
        session = Session(engine, expire_on_commit=False)
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_request_db_session] = override_session
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()
    engine.dispose()


def register(client, email, password="correct horse battery staple"):
    response = client.post("/api/auth/register", json={"email": email, "password": password})
    assert response.status_code == 201, response.text
    return response.json()


def login(client, email, password="correct horse battery staple"):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def promote(engine, email, role):
    with Session(engine) as session:
        user = session.scalar(select(User).where(User.email == email))
        set_user_roles(session, user, [role])
        session.commit()


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_patient_creation_validation_duplicate_and_audit(patient_client):
    client, engine = patient_client
    register(client, "clinician@example.test")
    promote(engine, "clinician@example.test", "clinician")
    token = login(client, "clinician@example.test")["access_token"]

    invalid = client.post("/api/patients", headers=auth(token), json={"patient_reference": "   "})
    assert invalid.status_code == 422

    created = client.post("/api/patients", headers=auth(token), json={"patient_reference": "SYNTH-P-001", "display_name": "Synthetic Patient"})
    assert created.status_code == 201
    patient = created.json()
    assert patient["patient_reference"] == "SYNTH-P-001"

    duplicate = client.post("/api/patients", headers=auth(token), json={"patient_reference": "SYNTH-P-001"})
    assert duplicate.status_code == 409

    with Session(engine) as session:
        audit = session.scalar(select(AuditLog).where(AuditLog.entity_id == patient["id"], AuditLog.action == "patient.create"))
        assert audit is not None
        assert audit.metadata_json == {}


def test_patient_pagination_search_and_update(patient_client):
    client, engine = patient_client
    register(client, "clinician2@example.test")
    promote(engine, "clinician2@example.test", "clinician")
    token = login(client, "clinician2@example.test")["access_token"]
    for reference in ("SYNTH-P-101", "SYNTH-P-102", "SYNTH-P-103"):
        response = client.post("/api/patients", headers=auth(token), json={"patient_reference": reference})
        assert response.status_code == 201

    page = client.get("/api/patients?limit=2&offset=1", headers=auth(token))
    assert page.status_code == 200
    assert page.json()["total"] == 3
    assert len(page.json()["patients"]) == 2

    search = client.get("/api/patients?search=102", headers=auth(token))
    assert search.status_code == 200
    assert [item["patient_reference"] for item in search.json()["patients"]] == ["SYNTH-P-102"]

    patient_id = search.json()["patients"][0]["id"]
    updated = client.patch(f"/api/patients/{patient_id}", headers=auth(token), json={"display_name": "Reviewed Synthetic"})
    assert updated.status_code == 200
    assert updated.json()["display_name"] == "Reviewed Synthetic"


def test_patient_cross_owner_access_and_role_permissions(patient_client):
    client, engine = patient_client
    register(client, "owner@example.test")
    register(client, "other@example.test")
    register(client, "reviewer@example.test")
    promote(engine, "owner@example.test", "clinician")
    promote(engine, "other@example.test", "clinician")
    owner_token = login(client, "owner@example.test")["access_token"]
    other_token = login(client, "other@example.test")["access_token"]
    reviewer_token = login(client, "reviewer@example.test")["access_token"]

    created = client.post("/api/patients", headers=auth(owner_token), json={"patient_reference": "SYNTH-OWNER-001"})
    patient_id = created.json()["id"]
    assert client.get(f"/api/patients/{patient_id}", headers=auth(other_token)).status_code == 404
    assert client.patch(f"/api/patients/{patient_id}", headers=auth(other_token), json={"display_name": "Nope"}).status_code == 404
    assert client.post("/api/patients", headers=auth(reviewer_token), json={"patient_reference": "SYNTH-REVIEWER-001"}).status_code == 403


def test_patient_archive_and_unauthorized_access(patient_client):
    client, engine = patient_client
    register(client, "archive@example.test")
    promote(engine, "archive@example.test", "clinician")
    token = login(client, "archive@example.test")["access_token"]
    created = client.post("/api/patients", headers=auth(token), json={"patient_reference": "SYNTH-ARCHIVE-001"})
    patient_id = created.json()["id"]
    archived = client.delete(f"/api/patients/{patient_id}", headers=auth(token))
    assert archived.status_code == 200
    assert archived.json()["is_active"] is False
    listed = client.get("/api/patients", headers=auth(token))
    assert all(item["id"] != patient_id for item in listed.json()["patients"])
    assert client.get("/api/patients").status_code == 401
