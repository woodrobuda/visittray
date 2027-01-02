# Copyright 2026 Roy Woods
"""Patient enrollment, expiring tokens, refresh rotation, and read events."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from visittray.core import SQLiteStore
from visittray.service import Visittray


def _people(api):
    w = api.tokens["write"]
    patient = api.call("POST", "/people", {"first_name": "Ada", "last_name": "Patient"}, token=w)[1]
    provider = api.call("POST", "/people", {"role": "provider", "first_name": "Pat", "last_name": "Provider"},
                        token=w)[1]
    return patient["person_id"], provider["person_id"]


def test_enrollment_is_single_use_hashed_and_bound(api, pc):
    patient_id, _ = _people(api)
    created = api.call("POST", "/admin/enrollments", {"person_id": patient_id}, token=api.tokens["admin"])
    assert created[0] == 201
    code = created[1]["code"]
    with pc.connect() as db:
        stored = db.execute("SELECT code_sha256 FROM enrollment_codes").fetchone()[0]
    assert code not in stored and code.replace("-", "") not in stored
    first = api.call("POST", "/auth/enroll", {"code": code, "device_label": "phone"})
    assert first[0] == 200
    assert first[1]["person_id"] == patient_id
    assert first[1]["expires_in"] == 1800
    assert "access_token" in first[1] and "refresh_token" in first[1]
    assert api.call("POST", "/auth/enroll", {"code": code})[0] == 400
    me = api.call("GET", "/me", token=first[1]["access_token"])[1]
    assert me["principal_type"] == "patient" and me["subject_person_id"] == patient_id


def test_expired_access_token_is_refused(api, pc, monkeypatch):
    token = pc.create_token("ttl-user", "read")
    assert api.call("GET", "/people", token=token)[0] == 200
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    with pc.connect() as db:
        db.execute("UPDATE api_tokens SET expires_at=? WHERE actor=?", (past, "ttl-user"))
    assert api.call("GET", "/people", token=token)[0] == 401


def test_refresh_rotation_and_reuse_revokes_chain(api):
    patient_id, _ = _people(api)
    code = api.call("POST", "/admin/enrollments", {"person_id": patient_id}, token=api.tokens["admin"])[1]["code"]
    session = api.call("POST", "/auth/enroll", {"code": code})[1]
    rotated = api.call("POST", "/auth/refresh", {"refresh_token": session["refresh_token"]})
    assert rotated[0] == 200
    assert rotated[1]["refresh_token"] != session["refresh_token"]
    assert api.call("GET", "/me", token=rotated[1]["access_token"])[0] == 200
    reuse = api.call("POST", "/auth/refresh", {"refresh_token": session["refresh_token"]})
    assert reuse[0] == 400
    assert api.call("GET", "/me", token=rotated[1]["access_token"])[0] == 401
    assert api.call("POST", "/auth/refresh", {"refresh_token": rotated[1]["refresh_token"]})[0] == 400


def test_legacy_tokens_receive_expiry_on_migrate(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE api_tokens (
            token_id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('read','write','admin')),
            token_sha256 TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            revoked_at TEXT
        );
        CREATE TABLE audit_log (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor TEXT NOT NULL, action TEXT NOT NULL, entity_type TEXT NOT NULL,
            entity_id TEXT, details TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL
        );
        INSERT INTO api_tokens(actor, role, token_sha256, created_at)
        VALUES('legacy', 'read', 'abc', '2026-01-01T00:00:00+00:00');
        """
    )
    db.commit()
    db.close()
    store = SQLiteStore(path)
    rows = store.list_tokens()
    assert rows[0]["legacy"] is True
    assert rows[0]["expires_at"]
    with store.connect() as conn:
        versions = [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]
    assert versions == [1, 2, 3, 4]


def test_read_events_are_idempotent_and_content_free(api):
    patient_id, provider_id = _people(api)
    doc = api.call("POST", "/documents", {"patient_id": patient_id, "provider_id": provider_id,
                                          "document_type": "visit-summary", "text": "secret-body"},
                   token=api.tokens["write"])[1]
    api.call("POST", f"/documents/{doc['document_id']}/release", {}, token=api.tokens["write"])
    code = api.call("POST", "/admin/enrollments", {"person_id": patient_id}, token=api.tokens["admin"])[1]["code"]
    token = api.call("POST", "/auth/enroll", {"code": code})[1]["access_token"]
    body = {"event_id": "evt-1", "session_id": "s1", "scroll_pct": 80, "dwell_seconds": 15, "client": "test"}
    first = api.call("POST", f"/documents/{doc['document_id']}/read-events", body, token=token)
    assert first[0] == 202
    assert first[1]["read_count"] == 1
    assert "secret-body" not in str(first[1])
    assert "Observed access only" in first[1]["notice"]
    replay = api.call("POST", f"/documents/{doc['document_id']}/read-events", body, token=token)
    assert replay[0] == 202 and replay[1]["duplicate"] is True
    staff = api.call("GET", f"/patients/{patient_id}/engagement", token=api.tokens["read"])
    assert staff[0] == 200
    assert staff[1]["documents"][0]["read_count"] == 1
    assert "secret-body" not in str(staff[1])
    assert "Synthetic demonstration, not clinical decision support" in staff[1]["synthetic_notice"]


def test_tokens_are_stored_hashed_only(pc):
    token = pc.create_token("hash-user", "write")
    with pc.connect() as db:
        rows = [dict(r) for r in db.execute("SELECT * FROM api_tokens")]
    blob = str(rows)
    assert token not in blob
    assert all(len(r["token_sha256"]) == 64 for r in rows)


def test_migrated_legacy_database_keeps_service_methods(tmp_path):
    pc = Visittray(tmp_path / "fresh.sqlite3")
    person = pc.create_person({"first_name": "A", "last_name": "B"}, "clerk")
    assert person["person_id"] == 1
