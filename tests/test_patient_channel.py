# Copyright 2026 Roy Woods
"""Phase 2 patient channel: release, learning, integration, outbox. Synthetic data only."""
from __future__ import annotations

import hashlib


def _seed(api, pc):
    w = api.tokens["write"]
    patient = api.call("POST", "/people", {"first_name": "Ada", "last_name": "Patient"}, token=w)[1]["person_id"]
    other = api.call("POST", "/people", {"first_name": "Bea", "last_name": "Patient"}, token=w)[1]["person_id"]
    provider = api.call("POST", "/people", {"role": "provider", "first_name": "Pat", "last_name": "Provider"},
                        token=w)[1]["person_id"]
    service = pc.create_token("pathway", "write", principal_type="service",
                              scopes="documents.write learning.write events.read care_team.write people.write")
    code = api.call("POST", "/admin/enrollments", {"person_id": patient}, token=api.tokens["admin"])[1]["code"]
    token = api.call("POST", "/auth/enroll", {"code": code})[1]["access_token"]
    return patient, other, provider, service, token


def test_patient_sees_released_items_only(api, pc):
    patient, other, provider, service, token = _seed(api, pc)
    hidden = api.call("POST", "/documents", {"patient_id": patient, "provider_id": provider,
                                             "document_type": "lab-summary", "summary": "pending",
                                             "text": "secret-lab"}, token=api.tokens["write"])[1]
    assert api.call("GET", f"/documents/{hidden['document_id']}", token=token)[0] == 404
    api.call("PUT", "/integrations/identity-map", {"external_ref": "SM-P-001", "person_id": patient}, token=service)
    ingested = api.call("POST", "/integrations/documents", {
        "patient_ref": "SM-P-001", "provider_id": provider, "document_type": "diagnosis-notice",
        "external_ref": "flag-1", "summary": "Condition flag", "text": "Synthetic flag body", "release": True,
    }, token=service, headers={"Idempotency-Key": "rel-1"})
    assert ingested[0] == 201
    assert "Synthetic demonstration, not clinical decision support" in ingested[1]["summary"]
    replay = api.call("POST", "/integrations/documents", {
        "patient_ref": "SM-P-001", "provider_id": provider, "document_type": "diagnosis-notice",
        "external_ref": "flag-1", "summary": "Condition flag", "text": "Synthetic flag body", "release": True,
    }, token=service, headers={"Idempotency-Key": "rel-1"})
    assert replay[0] == 201
    docs = api.call("GET", "/documents", token=token)[1]
    assert any(d["document_id"] == ingested[1]["document_id"] for d in docs)
    assert all(d["patient_id"] == patient for d in docs)
    other_code = api.call("POST", "/admin/enrollments", {"person_id": other}, token=api.tokens["admin"])[1]["code"]
    other_tok = api.call("POST", "/auth/enroll", {"code": other_code})[1]["access_token"]
    assert api.call("GET", f"/documents/{ingested[1]['document_id']}", token=other_tok)[0] == 404


def test_learning_read_and_outbox(api, pc):
    patient, _, _, service, token = _seed(api, pc)
    body = "Wash hands. Synthetic education."
    digest = hashlib.sha256(body.encode()).hexdigest()
    item = api.call("PUT", "/integrations/learning-items/edu-1", {
        "patient_id": patient, "slug": "basics", "revision": 1, "title": "Basics",
        "body": body, "body_sha256": digest,
    }, token=service)
    assert item[0] == 200
    listed = api.call("GET", "/learning", token=token)[1]
    assert listed[0]["title"] == "Basics"
    assert "body" not in listed[0]
    opened = api.call("GET", f"/learning/{listed[0]['item_id']}", token=token)
    assert opened[0] == 200 and opened[1]["body"] == body
    event = api.call("POST", f"/learning/{listed[0]['item_id']}/read-events",
                     {"event_id": "lr-1", "scroll_pct": 70, "dwell_seconds": 11}, token=token)
    assert event[0] == 202 and event[1]["read_count"] == 1
    notes = api.call("GET", "/notifications", token=token)[1]
    assert notes[0]["text"] == "A new learning item is available"
    assert "Basics" not in str(notes)
    feed = api.call("GET", "/integrations/events?after=0", token=service)[1]
    types = {e["event_type"] for e in feed["events"]}
    assert "learning.delivered" in types and "learning.first_open" in types
    assert all("body" not in e["payload"] for e in feed["events"])


def test_wrong_learning_hash_rejected(api, pc):
    patient, _, _, service, _ = _seed(api, pc)
    status = api.call("PUT", "/integrations/learning-items/edu-bad", {
        "patient_id": patient, "slug": "basics", "revision": 1, "title": "Basics",
        "body": "text", "body_sha256": "00" * 32,
    }, token=service)[0]
    assert status == 400
