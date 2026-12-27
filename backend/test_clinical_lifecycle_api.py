"""Synthetic FastAPI lifecycle contract and authorization tests."""

from sqlalchemy import select

from app.models import ClinicalRecord, ClinicalValue
from test_clinical_record_api import (  # noqa: F401
    clinical_record_api, setup_record, client_for, clear_overrides,
)


def _created(context):
    session, _, _, _ = context
    report, ocr = setup_record(context)
    app, client = client_for(context, "owner")
    response = client.post(f"/api/reports/{report.id}/clinical-records", json={"ocr_result_id": ocr.id})
    assert response.status_code == 201, response.text
    return app, client, response.json()


def test_lifecycle_api_complete_and_histories(clinical_record_api):
    context = clinical_record_api
    app, client, created = _created(context)
    record_id = created["id"]
    try:
        started = client.post(f"/api/clinical-records/{record_id}/review/start", json={"expected_revision": 1})
        assert started.status_code == 200, started.text
        assert started.json()["status"] == "in_review"
        assert started.json()["revision"] == 2
        stale = client.post(f"/api/clinical-records/{record_id}/review/complete", json={"expected_revision": 1})
        assert stale.status_code == 409
        rejected = client.post(f"/api/clinical-records/{record_id}/review/complete", json={"expected_revision": 2})
        assert rejected.status_code == 409
        revision = 2
        for value in created["values"]:
            disposition = "verified_original" if value["original_value"] is not None and (
                value["canonical_numeric_value"] is not None or value["canonical_categorical_value"] is not None
            ) else "verified_missing"
            verified = client.post(
                f"/api/clinical-records/{record_id}/values/{value['id']}/verify",
                json={"expected_revision": revision, "disposition": disposition},
            )
            assert verified.status_code == 200, verified.text
            revision = verified.json()["revision"]
            history = client.get(f"/api/clinical-records/{record_id}/values/{value['id']}/verification-history")
            assert history.status_code == 200 and len(history.json()["events"]) == 1
        completed = client.post(f"/api/clinical-records/{record_id}/review/complete",
                                json={"expected_revision": revision})
        assert completed.status_code == 200, completed.text
        revision = completed.json()["revision"]
        unconfirmed = client.post(f"/api/clinical-records/{record_id}/finalize",
                                  json={"expected_revision": revision, "confirmed": False})
        assert unconfirmed.status_code == 422
        finalized = client.post(f"/api/clinical-records/{record_id}/finalize",
                                json={"expected_revision": revision, "confirmed": True})
        assert finalized.status_code == 200, finalized.text
        assert finalized.json()["status"] == "finalized" and finalized.json()["finalized_at"]
        again = client.post(f"/api/clinical-records/{record_id}/finalize",
                            json={"expected_revision": finalized.json()["revision"], "confirmed": True})
        assert again.status_code == 409
        lifecycle = client.get(f"/api/clinical-records/{record_id}/lifecycle")
        assert lifecycle.status_code == 200
        assert [event["action"] for event in lifecycle.json()["events"]] == ["start_review", "complete_review", "finalize"]
        assert "extracted_text" not in lifecycle.text and "storage_key" not in lifecycle.text
    finally:
        clear_overrides(app)


def test_lifecycle_api_roles_and_correction_revision(clinical_record_api):
    context = clinical_record_api
    app, client, created = _created(context)
    record_id = created["id"]
    age = next(value for value in created["values"] if value["field_key"] == "age")
    try:
        for role, code in (("admin", 403), ("reviewer", 403), ("other", 404)):
            app, client = client_for(context, role)
            response = client.post(f"/api/clinical-records/{record_id}/review/start",
                                   json={"expected_revision": 1})
            assert response.status_code == code, response.text
        app, client = client_for(context, "owner")
        invalid = client.post(f"/api/clinical-records/{record_id}/review/start",
                              json={"expected_revision": 1, "actor_user_id": "forged"})
        assert invalid.status_code == 422
        correction = client.patch(f"/api/clinical-records/{record_id}/values/{age['id']}",
                                  json={"reviewed_value": "30", "reviewed_unit": "years",
                                        "reason": "synthetic", "expected_revision": 1})
        assert correction.status_code == 200, correction.text
        assert correction.json()["revision"] == 2
        missing_revision = client.patch(f"/api/clinical-records/{record_id}/values/{age['id']}",
                                        json={"reviewed_value": "31", "reviewed_unit": "years",
                                              "reason": "synthetic"})
        assert missing_revision.status_code == 422
        stale = client.patch(f"/api/clinical-records/{record_id}/values/{age['id']}",
                             json={"reviewed_value": "31", "reviewed_unit": "years",
                                   "reason": "synthetic", "expected_revision": 1})
        assert stale.status_code == 409
        session = context[0]
        assert session.scalar(select(ClinicalRecord.revision).where(ClinicalRecord.id == record_id)) == 2
    finally:
        clear_overrides(app)
