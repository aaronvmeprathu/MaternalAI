import io

import fitz
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.auth.service import set_user_roles
from app.db.base import Base
from app.db.session import get_request_db_session
from app.models import AuditLog, MedicalReport, User
from app.services.report_storage_service import ReportStorageService, get_report_storage_service


def make_pdf(text: str = "Synthetic report") -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    output = io.BytesIO()
    document.save(output)
    document.close()
    return output.getvalue()


@pytest.fixture
def report_api(monkeypatch, tmp_path):
    monkeypatch.setenv("MATERNALAI_JWT_SECRET", "test-secret-that-is-longer-than-thirty-two-characters")
    engine = create_engine(
        "sqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    storage = ReportStorageService(tmp_path / "private-reports")
    from main import app

    def override_session():
        session = Session(engine, expire_on_commit=False)
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_request_db_session] = override_session
    app.dependency_overrides[get_report_storage_service] = lambda: storage
    with TestClient(app) as client:
        yield client, engine, storage
    app.dependency_overrides.clear()
    engine.dispose()


def register(client, email):
    response = client.post("/api/auth/register", json={"email": email, "password": "correct horse battery staple"})
    assert response.status_code == 201, response.text


def promote(engine, email, role):
    with Session(engine) as session:
        user = session.scalar(select(User).where(User.email == email))
        set_user_roles(session, user, [role])
        session.commit()


def login(client, email):
    response = client.post("/api/auth/login", json={"email": email, "password": "correct horse battery staple"})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def create_patient(client, headers, reference):
    response = client.post("/api/patients", headers=headers, json={"patient_reference": reference})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_authenticated_upload_metadata_download_and_archive(report_api):
    client, engine, storage = report_api
    register(client, "report-owner@example.test")
    promote(engine, "report-owner@example.test", "clinician")
    headers = login(client, "report-owner@example.test")
    patient_id = create_patient(client, headers, "SYNTH-API-001")
    content = make_pdf("private synthetic content")

    uploaded = client.post(
        f"/api/patients/{patient_id}/reports",
        headers=headers,
        files={"file": ("synthetic-report.pdf", content, "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text
    report = uploaded.json()
    assert report["patient_id"] == patient_id
    assert "storage_key" not in report
    assert "storage_dir" not in report

    metadata = client.get(f"/api/reports/{report['id']}", headers=headers)
    assert metadata.status_code == 200
    assert "storage_key" not in metadata.json()

    downloaded = client.get(f"/api/reports/{report['id']}/download", headers=headers)
    assert downloaded.status_code == 200
    assert downloaded.content == content
    downloaded_before_archive = downloaded.content
    assert "synthetic-report.pdf" in downloaded.headers["content-disposition"]

    archived = client.delete(f"/api/reports/{report['id']}", headers=headers)
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"
    private_files = list(storage.storage_dir.rglob("*.pdf"))
    assert len(private_files) == 1
    assert private_files[0].read_bytes() == downloaded_before_archive == content
    assert client.get(f"/api/reports/{report['id']}", headers=headers).status_code == 404
    assert client.get(f"/api/reports/{report['id']}/download", headers=headers).status_code == 404
    assert client.get(f"/api/patients/{patient_id}/reports", headers=headers).json()["total"] == 0
    assert client.get(f"/api/patients/{patient_id}/reports?include_archived=true", headers=headers).json()["total"] == 1

    with Session(engine) as session:
        audits = session.scalars(select(AuditLog).where(AuditLog.entity_id == report["id"])).all()
        assert {audit.action for audit in audits} == {"report.upload", "report.archive"}
        assert all("private synthetic content" not in str(audit.metadata_json) for audit in audits)


def test_authentication_validation_duplicate_and_pagination(report_api):
    client, engine, _ = report_api
    register(client, "validation-owner@example.test")
    promote(engine, "validation-owner@example.test", "clinician")
    headers = login(client, "validation-owner@example.test")
    patient_id = create_patient(client, headers, "SYNTH-API-002")

    assert client.post(f"/api/patients/{patient_id}/reports", files={"file": ("report.pdf", make_pdf(), "application/pdf")}).status_code == 401
    assert client.post(f"/api/patients/{patient_id}/reports", headers=headers, files={"file": ("report.txt", b"text", "text/plain")}).status_code == 400

    content = make_pdf("duplicate")
    first = client.post(f"/api/patients/{patient_id}/reports", headers=headers, files={"file": ("one.pdf", content, "application/pdf")})
    assert first.status_code == 201
    duplicate = client.post(f"/api/patients/{patient_id}/reports", headers=headers, files={"file": ("two.pdf", content, "application/pdf")})
    assert duplicate.status_code == 409
    assert "storage_key" not in duplicate.text

    for index in range(2, 5):
        different = client.post(
            f"/api/patients/{patient_id}/reports",
            headers=headers,
            files={"file": (f"report-{index}.pdf", make_pdf(str(index)), "application/pdf")},
        )
        assert different.status_code == 201
    page = client.get(f"/api/patients/{patient_id}/reports?limit=2&offset=1", headers=headers)
    assert page.status_code == 200
    assert page.json()["total"] == 4
    assert len(page.json()["reports"]) == 2


def test_ownership_admin_access_and_reviewer_denial(report_api):
    client, engine, _ = report_api
    for email in ("owner-api@example.test", "other-api@example.test", "admin-api@example.test", "reviewer-api@example.test"):
        register(client, email)
    for email, role in (("owner-api@example.test", "clinician"), ("other-api@example.test", "clinician"), ("admin-api@example.test", "administrator")):
        promote(engine, email, role)
    owner_headers = login(client, "owner-api@example.test")
    other_headers = login(client, "other-api@example.test")
    admin_headers = login(client, "admin-api@example.test")
    reviewer_headers = login(client, "reviewer-api@example.test")
    owner_patient = create_patient(client, owner_headers, "SYNTH-API-OWNER")
    other_patient = create_patient(client, other_headers, "SYNTH-API-OTHER")

    created = client.post(f"/api/patients/{owner_patient}/reports", headers=owner_headers, files={"file": ("owner.pdf", make_pdf(), "application/pdf")})
    assert created.status_code == 201
    report_id = created.json()["id"]
    assert client.get(f"/api/reports/{report_id}", headers=other_headers).status_code == 404
    assert client.get(f"/api/reports/{report_id}/download", headers=other_headers).status_code == 404
    assert client.delete(f"/api/reports/{report_id}", headers=other_headers).status_code == 404
    assert client.get(f"/api/patients/{owner_patient}/reports", headers=reviewer_headers).status_code == 403
    assert client.get(f"/api/reports/{report_id}", headers=reviewer_headers).status_code == 403
    assert client.get(f"/api/reports/{report_id}/download", headers=reviewer_headers).status_code == 403
    assert client.delete(f"/api/reports/{report_id}", headers=reviewer_headers).status_code == 403
    assert client.post(f"/api/patients/{owner_patient}/reports", headers=reviewer_headers, files={"file": ("reviewer.pdf", make_pdf(), "application/pdf")}).status_code == 403
    assert client.get(f"/api/reports/{report_id}", headers=admin_headers).status_code == 200
    assert client.get(f"/api/reports/{report_id}/download", headers=admin_headers).status_code == 200
    admin_list = client.get(f"/api/patients/{owner_patient}/reports", headers=admin_headers)
    assert admin_list.status_code == 200
    assert admin_list.json()["total"] == 1
    admin_upload = client.post(f"/api/patients/{other_patient}/reports", headers=admin_headers, files={"file": ("admin.pdf", make_pdf("admin"), "application/pdf")})
    assert admin_upload.status_code == 201
    assert client.delete(f"/api/reports/{report_id}", headers=admin_headers).status_code == 200


def test_oversized_upload_is_rejected(report_api):
    client, engine, storage = report_api
    storage.max_size_bytes = 10
    register(client, "size-owner@example.test")
    promote(engine, "size-owner@example.test", "clinician")
    headers = login(client, "size-owner@example.test")
    patient_id = create_patient(client, headers, "SYNTH-API-SIZE")
    response = client.post(f"/api/patients/{patient_id}/reports", headers=headers, files={"file": ("large.pdf", make_pdf(), "application/pdf")})
    assert response.status_code == 413


def test_storage_failure_returns_safe_error_and_request_rolls_back(report_api):
    client, engine, _ = report_api
    register(client, "rollback-api@example.test")
    promote(engine, "rollback-api@example.test", "clinician")
    headers = login(client, "rollback-api@example.test")
    patient_id = create_patient(client, headers, "SYNTH-API-ROLLBACK")

    class FailingStorage:
        def store(self, filename, source):
            raise OSError("synthetic storage failure")

    from main import app

    app.dependency_overrides[get_report_storage_service] = lambda: FailingStorage()
    try:
        response = client.post(
            f"/api/patients/{patient_id}/reports",
            headers=headers,
            files={"file": ("rollback.pdf", make_pdf(), "application/pdf")},
        )
    finally:
        app.dependency_overrides[get_report_storage_service] = lambda: report_api[2]
    assert response.status_code == 503
    assert "synthetic storage failure" not in response.text
    with Session(engine) as session:
        assert session.scalars(select(MedicalReport)).all() == []


def test_malicious_original_filename_is_normalized_for_download_header(report_api):
    client, engine, _ = report_api
    register(client, "filename-owner@example.test")
    promote(engine, "filename-owner@example.test", "clinician")
    headers = login(client, "filename-owner@example.test")
    patient_id = create_patient(client, headers, "SYNTH-API-FILENAME")
    malicious = "..\\..\\evil\r\nX-Injected: yes\x00\u202e秘密?.pdf"
    uploaded = client.post(
        f"/api/patients/{patient_id}/reports",
        headers=headers,
        files={"file": (malicious, make_pdf("filename safety"), "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text
    report_id = uploaded.json()["id"]
    downloaded = client.get(f"/api/reports/{report_id}/download", headers=headers)
    disposition = downloaded.headers["content-disposition"]
    assert downloaded.status_code == 200
    assert "\r" not in disposition and "\n" not in disposition
    assert "X-Injected:" not in disposition
    assert ":" not in disposition.split("filename=", 1)[-1]
    assert ".." not in disposition
    assert "\x00" not in disposition and "\u202e" not in disposition
    assert ".pdf" in disposition


def test_storage_read_failure_returns_generic_error(report_api):
    client, engine, storage = report_api
    register(client, "read-failure@example.test")
    promote(engine, "read-failure@example.test", "clinician")
    headers = login(client, "read-failure@example.test")
    patient_id = create_patient(client, headers, "SYNTH-API-READ")
    uploaded = client.post(f"/api/patients/{patient_id}/reports", headers=headers, files={"file": ("read.pdf", make_pdf(), "application/pdf")})
    assert uploaded.status_code == 201
    report_id = uploaded.json()["id"]

    class FailingReadStorage:
        def open_for_read(self, storage_key):
            raise OSError("private absolute path must not escape")

    from main import app

    app.dependency_overrides[get_report_storage_service] = lambda: FailingReadStorage()
    try:
        response = client.get(f"/api/reports/{report_id}/download", headers=headers)
    finally:
        app.dependency_overrides[get_report_storage_service] = lambda: storage
    assert response.status_code == 503
    assert "private absolute path" not in response.text
    assert "storage_key" not in response.text


def test_database_persistence_failure_rolls_back_request_and_cleans_file(report_api):
    client, engine, storage = report_api
    register(client, "db-failure@example.test")
    promote(engine, "db-failure@example.test", "clinician")
    headers = login(client, "db-failure@example.test")
    patient_id = create_patient(client, headers, "SYNTH-API-DBFAIL")

    def fail_before_insert(mapper, connection, target):
        raise RuntimeError("synthetic database failure")

    event.listen(MedicalReport, "before_insert", fail_before_insert)
    try:
        response = client.post(
            f"/api/patients/{patient_id}/reports",
            headers=headers,
            files={"file": ("db-failure.pdf", make_pdf(), "application/pdf")},
        )
    finally:
        event.remove(MedicalReport, "before_insert", fail_before_insert)
    assert response.status_code == 500
    assert "synthetic database failure" not in response.text
    assert list(storage.storage_dir.rglob("*.pdf")) == []
    with Session(engine) as session:
        assert session.scalars(select(MedicalReport)).all() == []
