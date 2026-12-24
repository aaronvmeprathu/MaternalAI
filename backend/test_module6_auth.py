from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import Session

from app.auth.service import AuthenticationError, bootstrap_admin
from app.db.base import Base
from app.db.session import get_request_db_session
from app.models import RefreshToken, Role, User


@pytest.fixture()
def auth_client(monkeypatch):
    monkeypatch.setenv("MATERNALAI_JWT_SECRET", "test-secret-that-is-longer-than-thirty-two-characters")
    monkeypatch.setenv("MATERNALAI_ACCESS_TOKEN_TTL_SECONDS", "900")
    engine = create_engine(
        "sqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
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


def register(client, email="reviewer@example.test", password="correct horse battery staple"):
    response = client.post("/api/auth/register", json={"email": email, "password": password, "display_name": "Test User"})
    assert response.status_code == 201, response.text
    return response.json()


def login(client, email="reviewer@example.test", password="correct horse battery staple"):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def test_registration_defaults_to_reviewer_and_hashes_password(auth_client):
    client, engine = auth_client
    user = register(client)
    assert user["roles"] == ["reviewer"]
    with Session(engine) as session:
        stored = session.scalar(select(User).where(User.email == "reviewer@example.test"))
        assert stored.password_hash != "correct horse battery staple"
        assert stored.password_hash.startswith("$argon2")


def test_public_registration_cannot_request_privileged_role(auth_client):
    client, _ = auth_client
    response = client.post("/api/auth/register", json={"email": "admin@example.test", "password": "correct horse battery staple", "roles": ["administrator"]})
    assert response.status_code == 422


def test_login_me_refresh_rotation_and_logout(auth_client):
    client, engine = auth_client
    register(client)
    tokens = login(client)
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me.status_code == 200
    assert me.json()["roles"] == ["reviewer"]

    rotated = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert rotated.status_code == 200
    new_tokens = rotated.json()
    old_again = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert old_again.status_code == 401

    logout = client.post("/api/auth/logout", json={"refresh_token": new_tokens["refresh_token"]})
    assert logout.status_code == 204
    after_logout = client.post("/api/auth/refresh", json={"refresh_token": new_tokens["refresh_token"]})
    assert after_logout.status_code == 401
    with Session(engine) as session:
        assert session.scalar(select(RefreshToken).where(RefreshToken.revoked_at.is_not(None))) is not None


def test_login_failures_are_generic_and_rate_limited(auth_client):
    client, _ = auth_client
    register(client, email="rate-limit@example.test")
    first = client.post("/api/auth/login", json={"email": "rate-limit@example.test", "password": "wrong password"})
    unknown = client.post("/api/auth/login", json={"email": "unknown@example.test", "password": "wrong password"})
    assert first.status_code == 401 and unknown.status_code == 401
    assert first.json()["detail"] == unknown.json()["detail"] == "Invalid email or password."
    for _ in range(4):
        client.post("/api/auth/login", json={"email": "rate-limit@example.test", "password": "wrong password"})
    limited = client.post("/api/auth/login", json={"email": "rate-limit@example.test", "password": "wrong password"})
    assert limited.status_code == 429


def test_bootstrap_is_one_time_and_does_not_use_default_credentials(auth_client):
    _, engine = auth_client
    with Session(engine) as session:
        admin = bootstrap_admin(session, email="bootstrap@example.test", password="a-secure-bootstrap-password")
        session.commit()
        assert {role.name for role in admin.roles} == {"administrator"}
        with pytest.raises(AuthenticationError):
            bootstrap_admin(session, email="second@example.test", password="another-secure-password")


def test_admin_role_assignment_and_reviewer_denial(auth_client):
    client, engine = auth_client
    register(client, email="admin@example.test")
    register(client, email="candidate@example.test")
    register(client, email="viewer@example.test")
    with Session(engine) as session:
        admin = session.scalar(select(User).where(User.email == "admin@example.test"))
        bootstrap_admin(session, email="unused@example.test", password="unused-password")
        # Promote the first account only through the service to create the initial administrator fixture.
        admin.roles = [session.scalar(select(Role).where(Role.name == "administrator"))]
        session.commit()

    admin_tokens = login(client, email="admin@example.test")
    candidate = client.get("/api/admin/users", headers={"Authorization": f"Bearer {admin_tokens['access_token']}"}).json()
    candidate_id = next(item["id"] for item in candidate if item["email"] == "candidate@example.test")
    assigned = client.patch(
        f"/api/admin/users/{candidate_id}/roles",
        headers={"Authorization": f"Bearer {admin_tokens['access_token']}"},
        json={"roles": ["clinician"]},
    )
    assert assigned.status_code == 200
    assert assigned.json()["roles"] == ["clinician"]

    reviewer_tokens = login(client, email="viewer@example.test")
    denied = client.get("/api/admin/users", headers={"Authorization": f"Bearer {reviewer_tokens['access_token']}"})
    assert denied.status_code == 403


def test_disabled_user_cannot_use_existing_access_token(auth_client):
    client, engine = auth_client
    register(client, email="disabled@example.test")
    tokens = login(client, email="disabled@example.test")
    with Session(engine) as session:
        user = session.scalar(select(User).where(User.email == "disabled@example.test"))
        user.is_active = False
        session.commit()
    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert response.status_code == 401
