"""Patient communication service on SQLite.

Hardened successor of visittray (ZIP E). Fixes: ``create_person`` failed for
the README's own example because omitted optional fields were inserted as NULL into NOT NULL
columns (E-7); provider requests/decisions now validate that the people involved are providers;
document text helpers no longer interpolate table names; the shared core fixes connection leaks,
unbounded bodies, the spoofable actor and unaudited reads (E-8).
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
from datetime import date, datetime
from typing import Any

from .core import (
    READ_NOTICE,
    SYNTHETIC_NOTICE,
    BadRequest,
    NotFound,
    SQLiteStore,
    add_seconds,
    enrollment_ttl_seconds,
    parse_int,
    parse_text,
    patient_access_ttl_seconds,
    utc_now,
)

PERSON_TEXT_FIELDS = ("first_name", "middle_name", "last_name", "suffix", "maiden_name", "street", "city",
                      "state", "postal_code", "phone", "sex", "language")
PERSON_FIELDS = frozenset({"role", "birth_date", "medical_record_number", *PERSON_TEXT_FIELDS})
ROLES = frozenset({"patient", "provider", "both"})
REVIEW_FIELDS = ("provider_name", "referred_provider", "patient_name", "patient_mrn", "summary",
                 "document_type", "failure_reason")
CHUNK = 255

SCHEMA = """
CREATE TABLE IF NOT EXISTS people (
    person_id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL CHECK(role IN ('patient','provider','both')),
    first_name TEXT NOT NULL DEFAULT '', middle_name TEXT NOT NULL DEFAULT '',
    last_name TEXT NOT NULL DEFAULT '', suffix TEXT NOT NULL DEFAULT '',
    maiden_name TEXT NOT NULL DEFAULT '', street TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT '',
    postal_code TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '',
    birth_date TEXT, sex TEXT NOT NULL DEFAULT '', language TEXT NOT NULL DEFAULT '',
    medical_record_number TEXT UNIQUE, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_people_name ON people(last_name, first_name);
CREATE TABLE IF NOT EXISTS specializations (
    specialization_id INTEGER PRIMARY KEY AUTOINCREMENT,
    short_name TEXT NOT NULL UNIQUE, description TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS provider_specializations (
    provider_id INTEGER NOT NULL REFERENCES people(person_id) ON DELETE CASCADE,
    specialization_id INTEGER NOT NULL REFERENCES specializations(specialization_id),
    PRIMARY KEY(provider_id, specialization_id)
);
CREATE TABLE IF NOT EXISTS appointments (
    appointment_id TEXT PRIMARY KEY,
    patient_id INTEGER NOT NULL REFERENCES people(person_id),
    provider_id INTEGER NOT NULL REFERENCES people(person_id),
    starts_at TEXT NOT NULL, remarks TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_appointments_patient ON appointments(patient_id, starts_at);
CREATE TABLE IF NOT EXISTS documents (
    document_id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES people(person_id),
    provider_id INTEGER NOT NULL REFERENCES people(person_id),
    created_at TEXT NOT NULL, document_type TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '', referring_provider TEXT NOT NULL DEFAULT '',
    other_provider TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_documents_patient ON documents(patient_id, created_at);
CREATE TABLE IF NOT EXISTS document_text (
    document_id INTEGER NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    part_number INTEGER NOT NULL, content TEXT NOT NULL, PRIMARY KEY(document_id, part_number)
);
CREATE TABLE IF NOT EXISTS provider_requests (
    document_id INTEGER PRIMARY KEY REFERENCES documents(document_id) ON DELETE CASCADE,
    requested_by INTEGER NOT NULL REFERENCES people(person_id),
    decided_by INTEGER REFERENCES people(person_id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
    requested_at TEXT NOT NULL, decided_at TEXT, decided_actor TEXT
);
CREATE TABLE IF NOT EXISTS review_queue (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_name TEXT NOT NULL DEFAULT '', referred_provider TEXT NOT NULL DEFAULT '',
    patient_name TEXT NOT NULL DEFAULT '', patient_mrn TEXT NOT NULL DEFAULT '',
    document_date TEXT, summary TEXT NOT NULL DEFAULT '', document_type TEXT NOT NULL DEFAULT '',
    failure_reason TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'open'
);
CREATE TABLE IF NOT EXISTS review_text (
    review_id INTEGER NOT NULL REFERENCES review_queue(review_id) ON DELETE CASCADE,
    part_number INTEGER NOT NULL, content TEXT NOT NULL, PRIMARY KEY(review_id, part_number)
);
"""


def _dt(value: Any, field: str) -> str:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).isoformat()
    except ValueError as exc:
        raise BadRequest(f"{field} must be an ISO-8601 date-time") from exc


def _chunks(text: str) -> list[tuple[int, str]]:
    return [(i, text[o:o + CHUNK]) for i, o in enumerate(range(0, len(text), CHUNK), 1)]


class Visittray(SQLiteStore):
    schema = SCHEMA

    # -- people --------------------------------------------------------------------
    @staticmethod
    def _role_of(db: sqlite3.Connection, person_id: int) -> str | None:
        row = db.execute("SELECT role FROM people WHERE person_id=?", (person_id,)).fetchone()
        return None if row is None else row["role"]

    def _require_role(self, db: sqlite3.Connection, person_id: int, role: str, field: str) -> None:
        if self._role_of(db, person_id) not in {role, "both"}:
            raise BadRequest(f"{field} must identify a {role}")

    @staticmethod
    def _person_data(data: dict[str, Any]) -> dict[str, Any]:
        extra = set(data) - PERSON_FIELDS
        if extra:
            raise BadRequest("Unsupported person fields: " + ", ".join(sorted(extra)))
        role = data.get("role", "patient")
        if role not in ROLES:
            raise BadRequest("role must be patient, provider, or both")
        # E-7 fix: omitted optional text fields become '' (columns are NOT NULL DEFAULT '').
        clean: dict[str, Any] = {f: parse_text(data.get(f), f, 120) for f in PERSON_TEXT_FIELDS}
        if not clean["first_name"] or not clean["last_name"]:
            raise BadRequest("first_name and last_name are required")
        clean["role"] = role
        birth = data.get("birth_date")
        try:
            clean["birth_date"] = date.fromisoformat(str(birth)).isoformat() if birth else None
        except ValueError as exc:
            raise BadRequest("birth_date must be YYYY-MM-DD") from exc
        clean["medical_record_number"] = parse_text(data.get("medical_record_number"), "medical_record_number",
                                                    64) or None
        return clean

    def create_person(self, data: dict[str, Any], actor: str) -> dict[str, Any]:
        clean = self._person_data(data)
        now = utc_now()
        with self.connect() as db:
            cur = db.execute(
                "INSERT INTO people(role,first_name,middle_name,last_name,suffix,maiden_name,street,city,state,"
                "postal_code,phone,sex,language,birth_date,medical_record_number,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (clean["role"], *(clean[f] for f in PERSON_TEXT_FIELDS), clean["birth_date"],
                 clean["medical_record_number"], now, now))
            self.audit(db, actor, "create_person", "person", cur.lastrowid)
            return dict(db.execute("SELECT * FROM people WHERE person_id=?", (cur.lastrowid,)).fetchone())

    def person(self, person_id: int, actor: str) -> dict[str, Any]:
        with self.connect() as db:
            row = db.execute("SELECT * FROM people WHERE person_id=?", (person_id,)).fetchone()
            if row is None:
                raise NotFound(f"No person found for id {person_id}")
            self.audit(db, actor, "read_person", "person", person_id)
            return dict(row)

    def search_people(self, actor: str, role: str | None = None, first_name: str = "", last_name: str = "",
                      mrn: str = "", limit: Any = 50) -> list[dict[str, Any]]:
        limit = parse_int(limit, "limit", 1, 200)
        if role not in (None, "", "patient", "provider"):
            raise BadRequest("role filter must be patient or provider")
        f, la, m = (parse_text(v, k, 100) for k, v in (("first_name", first_name), ("last_name", last_name),
                                                        ("mrn", mrn)))
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM people WHERE (?='' OR role=? OR role='both') AND (?='' OR first_name LIKE ?) "
                "AND (?='' OR last_name LIKE ?) AND (?='' OR medical_record_number LIKE ?) "
                "ORDER BY last_name, first_name LIMIT ?",
                (role or "", role or "", f, f"%{f}%", la, f"%{la}%", m, f"%{m}%", limit)).fetchall()
            self.audit(db, actor, "search_people", "person", None, {"results": len(rows)})
            return [dict(r) for r in rows]

    def add_specialization(self, short_name: Any, description: Any, actor: str) -> dict[str, Any]:
        short = parse_text(short_name, "short_name", 40, required=True)
        with self.connect() as db:
            cur = db.execute("INSERT INTO specializations(short_name,description) VALUES(?,?)",
                             (short, parse_text(description, "description", 500)))
            self.audit(db, actor, "add_specialization", "specialization", cur.lastrowid)
            return dict(db.execute("SELECT * FROM specializations WHERE specialization_id=?",
                                   (cur.lastrowid,)).fetchone())

    def assign_specialization(self, provider_id: int, specialization_id: int, actor: str) -> dict[str, Any]:
        with self.connect() as db:
            self._require_role(db, provider_id, "provider", "provider_id")
            if db.execute("SELECT 1 FROM specializations WHERE specialization_id=?",
                          (specialization_id,)).fetchone() is None:
                raise NotFound(f"Unknown specialization {specialization_id}")
            db.execute("INSERT INTO provider_specializations VALUES(?,?)", (provider_id, specialization_id))
            self.audit(db, actor, "assign_specialization", "person", provider_id,
                       {"specialization_id": specialization_id})
        return {"provider_id": provider_id, "specialization_id": specialization_id}

    # -- appointments ----------------------------------------------------------------
    def create_appointment(self, data: dict[str, Any], actor: str) -> dict[str, Any]:
        appointment_id = parse_text(data.get("appointment_id"), "appointment_id", 64, required=True)
        if not data.get("starts_at"):
            raise BadRequest("starts_at is required")
        starts = _dt(data["starts_at"], "starts_at")
        patient_id = parse_int(data.get("patient_id"), "patient_id", 1)
        provider_id = parse_int(data.get("provider_id"), "provider_id", 1)
        with self.connect() as db:
            self._require_role(db, patient_id, "patient", "patient_id")
            self._require_role(db, provider_id, "provider", "provider_id")
            db.execute("INSERT INTO appointments VALUES(?,?,?,?,?,?)",
                       (appointment_id, patient_id, provider_id, starts,
                        parse_text(data.get("remarks"), "remarks", 2000), utc_now()))
            self.audit(db, actor, "create_appointment", "appointment", appointment_id)
            return dict(db.execute("SELECT * FROM appointments WHERE appointment_id=?",
                                   (appointment_id,)).fetchone())

    def list_appointments(self, actor: str, patient_id: int | None = None,
                          provider_id: int | None = None, limit: Any = 500) -> list[dict[str, Any]]:
        limit = parse_int(limit, "limit", 1, 1000)
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM appointments WHERE (? IS NULL OR patient_id=?) AND (? IS NULL OR provider_id=?) "
                "ORDER BY starts_at LIMIT ?", (patient_id, patient_id, provider_id, provider_id, limit)).fetchall()
            self.audit(db, actor, "list_appointments", "appointment", None, {"results": len(rows)})
            return [dict(r) for r in rows]

    # -- documents -------------------------------------------------------------------
    @staticmethod
    def _document(db: sqlite3.Connection, document_id: int) -> dict[str, Any]:
        row = db.execute("SELECT * FROM documents WHERE document_id=?", (document_id,)).fetchone()
        if row is None:
            raise NotFound(f"No document found for id {document_id}")
        result = dict(row)
        result["text"] = "".join(r[0] for r in db.execute(
            "SELECT content FROM document_text WHERE document_id=? ORDER BY part_number", (document_id,)))
        req = db.execute("SELECT * FROM provider_requests WHERE document_id=?", (document_id,)).fetchone()
        result["request"] = dict(req) if req else None
        return result

    def create_document(self, data: dict[str, Any], actor: str) -> dict[str, Any]:
        patient_id = parse_int(data.get("patient_id"), "patient_id", 1)
        provider_id = parse_int(data.get("provider_id"), "provider_id", 1)
        doc_type = parse_text(data.get("document_type"), "document_type", 64, required=True)
        doc_date = _dt(data["created_at"], "created_at") if data.get("created_at") else utc_now()
        text = parse_text(data.get("text"), "text", 200_000)
        requested_by = data.get("requested_by")
        with self.connect() as db:
            self._require_role(db, patient_id, "patient", "patient_id")
            self._require_role(db, provider_id, "provider", "provider_id")
            if requested_by is not None:
                requested_by = parse_int(requested_by, "requested_by", 1)
                self._require_role(db, requested_by, "provider", "requested_by")
            visibility = "patient" if doc_type in {"patient-message", "patient-check-in"} else "staff"
            cur = db.execute(
                "INSERT INTO documents(patient_id,provider_id,created_at,document_type,summary,referring_provider,"
                "other_provider,visibility) VALUES(?,?,?,?,?,?,?,?)",
                (patient_id, provider_id, doc_date, doc_type, parse_text(data.get("summary"), "summary", 2000),
                 parse_text(data.get("referring_provider"), "referring_provider", 200),
                 parse_text(data.get("other_provider"), "other_provider", 200), visibility))
            doc_id = cur.lastrowid
            db.executemany("INSERT INTO document_text(document_id,part_number,content) VALUES(?,?,?)",
                           ((doc_id, n, c) for n, c in _chunks(text)))
            if requested_by is not None:
                db.execute("INSERT INTO provider_requests(document_id,requested_by,requested_at) VALUES(?,?,?)",
                           (doc_id, requested_by, utc_now()))
            self.audit(db, actor, "create_document", "document", doc_id)
            return self._document(db, doc_id)

    def get_document(self, document_id: int, actor: str) -> dict[str, Any]:
        with self.connect() as db:
            doc = self._document(db, document_id)
            self.audit(db, actor, "read_document", "document", document_id)
            return doc

    def list_documents(self, actor: str, patient_id: int | None = None, provider_id: int | None = None,
                       limit: Any = 100, released_only: bool = False) -> list[dict[str, Any]]:
        limit = parse_int(limit, "limit", 1, 500)
        with self.connect() as db:
            ids = [r[0] for r in db.execute(
                "SELECT document_id FROM documents WHERE (? IS NULL OR patient_id=?) AND (? IS NULL OR provider_id=?) "
                "AND (?=0 OR visibility='patient') "
                "ORDER BY created_at DESC LIMIT ?",
                (patient_id, patient_id, provider_id, provider_id, 1 if released_only else 0, limit))]
            docs = [self._document(db, i) for i in ids]
            self.audit(db, actor, "list_documents", "document", None, {"results": len(docs)})
            return docs

    def decide_request(self, document_id: int, decision: Any, decided_by: int, actor: str) -> dict[str, Any]:
        if decision not in {"approved", "rejected"}:
            raise BadRequest("decision must be approved or rejected")
        with self.connect() as db:
            self._require_role(db, decided_by, "provider", "decided_by")
            cur = db.execute("UPDATE provider_requests SET status=?, decided_by=?, decided_at=?, decided_actor=? "
                             "WHERE document_id=? AND status='pending'",
                             (decision, decided_by, utc_now(), actor, document_id))
            if cur.rowcount == 0:
                raise NotFound("No pending provider request for this document")
            self.audit(db, actor, "decide_request", "document", document_id, {"decision": decision})
            return dict(db.execute("SELECT * FROM provider_requests WHERE document_id=?", (document_id,)).fetchone())

    # -- review queue ----------------------------------------------------------------
    @staticmethod
    def _review(db: sqlite3.Connection, review_id: int) -> dict[str, Any]:
        row = db.execute("SELECT * FROM review_queue WHERE review_id=?", (review_id,)).fetchone()
        if row is None:
            raise NotFound(f"No review found for id {review_id}")
        result = dict(row)
        result["text"] = "".join(r[0] for r in db.execute(
            "SELECT content FROM review_text WHERE review_id=? ORDER BY part_number", (review_id,)))
        return result

    def add_review(self, data: dict[str, Any], actor: str) -> dict[str, Any]:
        extra = set(data) - {*REVIEW_FIELDS, "document_date", "text"}
        if extra:
            raise BadRequest("Unsupported review fields: " + ", ".join(sorted(extra)))
        values = {f: parse_text(data.get(f), f, 2000) for f in REVIEW_FIELDS}
        doc_date = _dt(data["document_date"], "document_date") if data.get("document_date") else None
        text = parse_text(data.get("text"), "text", 200_000)
        with self.connect() as db:
            cur = db.execute(
                "INSERT INTO review_queue(provider_name,referred_provider,patient_name,patient_mrn,summary,"
                "document_type,failure_reason,document_date) VALUES(?,?,?,?,?,?,?,?)",
                (*(values[f] for f in REVIEW_FIELDS), doc_date))
            rid = cur.lastrowid
            db.executemany("INSERT INTO review_text(review_id,part_number,content) VALUES(?,?,?)",
                           ((rid, n, c) for n, c in _chunks(text)))
            self.audit(db, actor, "queue_review", "review", rid)
            return self._review(db, rid)

    def get_review(self, review_id: int, actor: str) -> dict[str, Any]:
        with self.connect() as db:
            review = self._review(db, review_id)
            self.audit(db, actor, "read_review", "review", review_id)
            return review

    def list_reviews(self, actor: str, status: str = "open", limit: Any = 100) -> list[dict[str, Any]]:
        if status not in {"open", "resolved"}:
            raise BadRequest("status must be open or resolved")
        limit = parse_int(limit, "limit", 1, 500)
        with self.connect() as db:
            ids = [r[0] for r in db.execute("SELECT review_id FROM review_queue WHERE status=? ORDER BY review_id "
                                            "LIMIT ?", (status, limit))]
            reviews = [self._review(db, i) for i in ids]
            self.audit(db, actor, "list_reviews", "review", None, {"results": len(reviews)})
            return reviews

    def resolve_review(self, review_id: int, actor: str) -> dict[str, Any]:
        with self.connect() as db:
            cur = db.execute("UPDATE review_queue SET status='resolved' WHERE review_id=?", (review_id,))
            if not cur.rowcount:
                raise NotFound(f"No review found for id {review_id}")
            self.audit(db, actor, "resolve_review", "review", review_id)
            return self._review(db, review_id)

    # -- enrollment and sessions -----------------------------------------------------
    def create_enrollment(self, person_id: int, actor: str, ttl_hours: Any = None) -> dict[str, Any]:
        person_id = parse_int(person_id, "person_id", 1)
        hours = (enrollment_ttl_seconds() // 3600 if ttl_hours in (None, "")
                 else parse_int(ttl_hours, "ttl_hours", 1, 168))
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        raw = "".join(secrets.choice(alphabet) for _ in range(12))
        code = f"{raw[0:4]}-{raw[4:8]}-{raw[8:12]}"
        now = utc_now()
        with self.connect() as db:
            self._require_role(db, person_id, "patient", "person_id")
            cur = db.execute(
                "INSERT INTO enrollment_codes(code_sha256,person_id,created_by,created_at,expires_at) "
                "VALUES(?,?,?,?,?)",
                (self._digest(code.replace("-", "")), person_id, actor, now, add_seconds(now, hours * 3600)))
            self.audit(db, actor, "create_enrollment", "enrollment", cur.lastrowid, {"person_id": person_id})
            return {
                "enrollment_id": cur.lastrowid,
                "code": code,
                "expires_at": add_seconds(now, hours * 3600),
                "person_id": person_id,
                "notice": SYNTHETIC_NOTICE,
            }

    def enroll(self, code: Any, device_label: Any = "") -> dict[str, Any]:
        presented = parse_text(code, "code", 32, required=True).upper().replace("-", "").replace(" ", "")
        label = parse_text(device_label, "device_label", 80)
        digest = self._digest(presented)
        now = utc_now()
        with self.connect() as db:
            row = db.execute("SELECT * FROM enrollment_codes WHERE code_sha256=?", (digest,)).fetchone()
            if row is None:
                self.audit(db, "anonymous", "enroll_failed", "enrollment", None, {"reason": "unknown"})
                raise BadRequest("enrollment code is invalid or expired")
            if row["used_at"] or row["expires_at"] <= now or row["attempts"] >= 5:
                db.execute("UPDATE enrollment_codes SET attempts=attempts+1 WHERE code_id=?", (row["code_id"],))
                self.audit(db, "anonymous", "enroll_failed", "enrollment", row["code_id"], {"reason": "unusable"})
                raise BadRequest("enrollment code is invalid or expired")
            person = db.execute("SELECT person_id, role FROM people WHERE person_id=?",
                                (row["person_id"],)).fetchone()
            if person is None or person["role"] not in {"patient", "both"}:
                raise BadRequest("enrollment code is invalid or expired")
            db.execute("UPDATE enrollment_codes SET used_at=? WHERE code_id=?", (now, row["code_id"]))
            self.audit(db, f"patient-{person['person_id']}", "enroll", "person", person["person_id"])
            person_id = person["person_id"]
        actor = f"patient-{person_id}"
        chain_id = secrets.token_hex(16)
        refresh = self.create_token(
            actor, "write", principal_type="patient", subject_person_id=person_id,
            kind="refresh", chain_id=chain_id, device_label=label, audit_actor=actor)
        refresh_row = self.lookup_refresh(refresh)
        access = self.create_token(
            actor, "write", principal_type="patient", subject_person_id=person_id,
            kind="access", parent_token_id=None if refresh_row is None else refresh_row["token_id"],
            chain_id=chain_id, device_label=label, audit_actor=actor)
        return {
            "access_token": access,
            "refresh_token": refresh,
            "expires_in": patient_access_ttl_seconds(),
            "person_id": person_id,
            "notice": READ_NOTICE,
            "synthetic_notice": SYNTHETIC_NOTICE,
        }

    def refresh_session(self, refresh_token: Any) -> dict[str, Any]:
        token = parse_text(refresh_token, "refresh_token", 256, required=True)
        row = self.lookup_refresh(token)
        now = utc_now()
        if row is None:
            raise BadRequest("refresh token is invalid")
        if row["revoked_at"]:
            self.revoke_chain(row["chain_id"], row["actor"], "token.reuse_detected")
            raise BadRequest("refresh token is invalid")
        if row["expires_at"] and row["expires_at"] <= now:
            raise BadRequest("refresh token is invalid")
        with self.connect() as db:
            db.execute("UPDATE api_tokens SET revoked_at=? WHERE token_id=?", (now, row["token_id"]))
            db.execute(
                "UPDATE api_tokens SET revoked_at=? WHERE chain_id=? AND token_kind='access' AND revoked_at IS NULL",
                (now, row["chain_id"]))
            self.audit(db, row["actor"], "refresh_token", "api_token", row["token_id"])
        new_refresh = self.create_token(
            row["actor"], row["role"], principal_type=row["principal_type"],
            subject_person_id=row["subject_person_id"], kind="refresh",
            parent_token_id=row["token_id"], chain_id=row["chain_id"],
            device_label=row["device_label"], audit_actor=row["actor"])
        new_refresh_row = self.lookup_refresh(new_refresh)
        access = self.create_token(
            row["actor"], row["role"], principal_type=row["principal_type"],
            subject_person_id=row["subject_person_id"], kind="access",
            parent_token_id=None if new_refresh_row is None else new_refresh_row["token_id"],
            chain_id=row["chain_id"], device_label=row["device_label"], audit_actor=row["actor"])
        ttl = patient_access_ttl_seconds() if row["principal_type"] == "patient" else None
        return {
            "access_token": access,
            "refresh_token": new_refresh,
            "expires_in": ttl or patient_access_ttl_seconds(),
            "person_id": row["subject_person_id"],
            "notice": READ_NOTICE,
        }

    def logout(self, principal_chain: str, actor: str) -> dict[str, Any]:
        self.revoke_chain(principal_chain, actor, "logout")
        return {"revoked": True}

    def me(self, principal: Any) -> dict[str, Any]:
        return {
            "actor": principal.actor,
            "role": principal.role,
            "principal_type": principal.principal_type,
            "subject_person_id": principal.subject_person_id,
            "expires_at": principal.expires_at,
            "token_id": principal.token_id,
        }

    # -- read events -----------------------------------------------------------------
    def record_read_event(self, document_id: int, patient_id: int, data: dict[str, Any], actor: str) -> dict[str, Any]:
        event_id = parse_text(data.get("event_id"), "event_id", 80, required=True)
        parse_text(data.get("session_id"), "session_id", 80)
        parse_text(data.get("client"), "client", 80)
        scroll = (0 if data.get("scroll_pct") in (None, "")
                  else parse_int(data.get("scroll_pct"), "scroll_pct", 0, 100))
        dwell = (0 if data.get("dwell_seconds") in (None, "")
                 else parse_int(data.get("dwell_seconds"), "dwell_seconds", 0, 3600))
        now = utc_now()
        with self.connect() as db:
            doc = db.execute("SELECT patient_id FROM documents WHERE document_id=?", (document_id,)).fetchone()
            if doc is None or doc["patient_id"] != patient_id:
                raise NotFound(f"No document found for id {document_id}")
            existing_event = db.execute("SELECT event_id FROM read_event_ids WHERE event_id=?", (event_id,)).fetchone()
            row = db.execute(
                "SELECT * FROM document_reads WHERE document_id=? AND patient_id=?",
                (document_id, patient_id)).fetchone()
            if existing_event:
                current = dict(row) if row else {
                    "document_id": document_id, "patient_id": patient_id, "first_read_at": now,
                    "last_read_at": now, "read_count": 0, "max_scroll_pct": 0, "dwell_seconds": 0,
                }
                current["recorded"] = True
                current["duplicate"] = True
                current["notice"] = READ_NOTICE
                current["synthetic_notice"] = SYNTHETIC_NOTICE
                return current
            db.execute("INSERT INTO read_event_ids(event_id, received_at) VALUES(?,?)", (event_id, now))
            if row is None:
                db.execute(
                    "INSERT INTO document_reads(document_id,patient_id,first_read_at,last_read_at,read_count,"
                    "max_scroll_pct,dwell_seconds) VALUES(?,?,?,?,1,?,?)",
                    (document_id, patient_id, now, now, scroll, dwell))
            else:
                db.execute(
                    "UPDATE document_reads SET last_read_at=?, read_count=read_count+1, "
                    "max_scroll_pct=MAX(max_scroll_pct, ?), dwell_seconds=dwell_seconds+? "
                    "WHERE document_id=? AND patient_id=?",
                    (now, scroll, dwell, document_id, patient_id))
            if row is None:
                self._outbox(db, "document.first_open", "document", document_id, patient_id,
                             {"document_id": document_id, "patient_id": patient_id})
            self.audit(db, actor, "read_event", "document", document_id,
                       {"patient_id": patient_id, "scroll_pct": scroll, "dwell_seconds": dwell})
            stored = dict(db.execute(
                "SELECT * FROM document_reads WHERE document_id=? AND patient_id=?",
                (document_id, patient_id)).fetchone())
        stored["recorded"] = True
        stored["duplicate"] = False
        stored["notice"] = READ_NOTICE
        stored["synthetic_notice"] = SYNTHETIC_NOTICE
        return stored

    def engagement(self, patient_id: int, actor: str) -> dict[str, Any]:
        patient_id = parse_int(patient_id, "patient_id", 1)
        with self.connect() as db:
            if db.execute("SELECT 1 FROM people WHERE person_id=?", (patient_id,)).fetchone() is None:
                raise NotFound(f"No person found for id {patient_id}")
            rows = [dict(r) for r in db.execute(
                "SELECT document_id, patient_id, first_read_at, last_read_at, read_count, max_scroll_pct, "
                "dwell_seconds FROM document_reads WHERE patient_id=? ORDER BY last_read_at DESC",
                (patient_id,))]
            self.audit(db, actor, "read_engagement", "person", patient_id, {"results": len(rows)})
        return {
            "patient_id": patient_id,
            "documents": rows,
            "notice": READ_NOTICE,
            "synthetic_notice": SYNTHETIC_NOTICE,
        }

    def _outbox(self, db: sqlite3.Connection, event_type: str, entity_type: str, entity_id: Any,
                patient_id: int | None, payload: dict[str, Any]) -> None:
        db.execute(
            "INSERT INTO event_outbox(event_type,entity_type,entity_id,patient_id,payload,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (event_type, entity_type, str(entity_id), patient_id,
             json.dumps(payload, sort_keys=True), utc_now()))

    def _notify(self, db: sqlite3.Connection, patient_id: int, kind: str, ref: str) -> None:
        db.execute(
            "INSERT OR IGNORE INTO notifications(patient_id,kind,ref,created_at) VALUES(?,?,?,?)",
            (patient_id, kind, ref, utc_now()))

    def resolve_patient_ref(self, external_ref: Any = None, patient_id: Any = None) -> int:
        if patient_id not in (None, ""):
            return parse_int(patient_id, "patient_id", 1)
        ref = parse_text(external_ref, "patient_ref", 64, required=True)
        with self.connect() as db:
            row = db.execute("SELECT person_id FROM identity_map WHERE external_ref=?", (ref,)).fetchone()
        if row is None:
            raise NotFound("No person found for id")
        return int(row["person_id"])

    def put_identity(self, external_ref: Any, person_id: Any, actor: str) -> dict[str, Any]:
        ref = parse_text(external_ref, "external_ref", 64, required=True)
        person_id = parse_int(person_id, "person_id", 1)
        with self.connect() as db:
            self._require_role(db, person_id, "patient", "person_id")
            db.execute(
                "INSERT INTO identity_map(external_ref,person_id) VALUES(?,?) "
                "ON CONFLICT(external_ref) DO UPDATE SET person_id=excluded.person_id",
                (ref, person_id))
            self.audit(db, actor, "put_identity", "person", person_id, {"external_ref": ref})
        return {"external_ref": ref, "person_id": person_id,
                "note": "Static synthetic placeholder for a later identity service"}

    def release_document(self, document_id: int, actor: str) -> dict[str, Any]:
        now = utc_now()
        with self.connect() as db:
            row = db.execute("SELECT * FROM documents WHERE document_id=?", (document_id,)).fetchone()
            if row is None:
                raise NotFound(f"No document found for id {document_id}")
            db.execute(
                "UPDATE documents SET visibility='patient', released_at=?, released_by=? WHERE document_id=?",
                (now, actor, document_id))
            kind = "notice" if row["document_type"] == "diagnosis-notice" else "result"
            self._notify(db, row["patient_id"], kind, str(document_id))
            self._outbox(db, "document.released", "document", document_id, row["patient_id"],
                         {"document_id": document_id, "patient_id": row["patient_id"]})
            self.audit(db, actor, "release_document", "document", document_id)
            return self._document(db, document_id)

    def ingest_release(self, data: dict[str, Any], actor: str) -> dict[str, Any]:
        patient_id = self.resolve_patient_ref(data.get("patient_ref"), data.get("patient_id"))
        provider_id = parse_int(data.get("provider_id"), "provider_id", 1)
        doc_type = parse_text(data.get("document_type"), "document_type", 64, required=True)
        if doc_type not in {"visit-summary", "lab-summary", "diagnosis-notice", "education-plan", "clinic-message"}:
            raise BadRequest("unsupported document_type")
        external_ref = parse_text(data.get("external_ref"), "external_ref", 80, required=True)
        text = parse_text(data.get("text"), "text", 200_000)
        summary = parse_text(data.get("summary"), "summary", 2000)
        if doc_type == "diagnosis-notice" and SYNTHETIC_NOTICE not in summary:
            summary = f"{SYNTHETIC_NOTICE}. {summary}".strip()
        digest = hashlib.sha256(text.encode()).hexdigest()
        with self.connect() as db:
            existing = db.execute(
                "SELECT document_id FROM documents WHERE source_system=? AND external_ref=?",
                ("staffmissive", external_ref)).fetchone()
            if existing:
                return self._document(db, existing["document_id"])
        created = self.create_document({
            "patient_id": patient_id, "provider_id": provider_id, "document_type": doc_type,
            "summary": summary, "text": text,
        }, actor)
        with self.connect() as db:
            db.execute(
                "UPDATE documents SET source_system=?, external_ref=?, content_sha256=? WHERE document_id=?",
                ("staffmissive", external_ref, digest, created["document_id"]))
        if data.get("release"):
            return self.release_document(created["document_id"], actor)
        return self.get_document(created["document_id"], actor)

    def put_learning_item(self, external_ref: Any, data: dict[str, Any], actor: str) -> dict[str, Any]:
        ref = parse_text(external_ref, "external_ref", 80, required=True)
        patient_id = self.resolve_patient_ref(data.get("patient_ref"), data.get("patient_id"))
        body = parse_text(data.get("body"), "body", 200_000, required=True)
        digest = hashlib.sha256(body.encode()).hexdigest()
        given = parse_text(data.get("body_sha256"), "body_sha256", 64, required=True)
        if given != digest:
            raise BadRequest("body_sha256 does not match body")
        title = parse_text(data.get("title"), "title", 200, required=True)
        slug = parse_text(data.get("slug"), "slug", 80, required=True)
        revision = parse_int(data.get("revision"), "revision", 1)
        now = utc_now()
        with self.connect() as db:
            existing = db.execute(
                "SELECT * FROM learning_items WHERE patient_id=? AND external_ref=?",
                (patient_id, ref)).fetchone()
            if existing:
                item = dict(existing)
                item.pop("body", None)
                return item
            cur = db.execute(
                "INSERT INTO learning_items(patient_id,external_ref,slug,revision,title,body,body_sha256,"
                "due_at,status,delivered_at) VALUES(?,?,?,?,?,?,?,?, 'assigned', ?)",
                (patient_id, ref, slug, revision, title, body, digest,
                 parse_text(data.get("due_at"), "due_at", 40) or None, now))
            self._notify(db, patient_id, "learning", ref)
            self._outbox(db, "learning.delivered", "learning", cur.lastrowid, patient_id,
                         {"item_id": cur.lastrowid, "patient_id": patient_id, "external_ref": ref})
            self.audit(db, actor, "put_learning", "learning", cur.lastrowid)
            item = dict(db.execute("SELECT * FROM learning_items WHERE item_id=?", (cur.lastrowid,)).fetchone())
        item.pop("body", None)
        item["notice"] = SYNTHETIC_NOTICE
        return item

    def list_learning(self, patient_id: int | None, actor: str) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT item_id, patient_id, external_ref, slug, revision, title, due_at, status, delivered_at "
                "FROM learning_items WHERE (? IS NULL OR patient_id=?) AND status='assigned' "
                "ORDER BY delivered_at DESC",
                (patient_id, patient_id)).fetchall()
            self.audit(db, actor, "list_learning", "learning", None, {"results": len(rows)})
            items = [dict(r) for r in rows]
        for item in items:
            item["notice"] = SYNTHETIC_NOTICE
        return items

    def get_learning(self, item_id: int, actor: str, patient_id: int | None = None) -> dict[str, Any]:
        with self.connect() as db:
            row = db.execute("SELECT * FROM learning_items WHERE item_id=?", (item_id,)).fetchone()
            if row is None or row["status"] != "assigned":
                raise NotFound(f"No learning item found for id {item_id}")
            if patient_id is not None and row["patient_id"] != patient_id:
                raise NotFound(f"No learning item found for id {item_id}")
            self.audit(db, actor, "read_learning", "learning", item_id)
            item = dict(row)
        item["notice"] = SYNTHETIC_NOTICE
        item["read_notice"] = READ_NOTICE
        return item

    def record_learning_read(self, item_id: int, patient_id: int, data: dict[str, Any], actor: str) -> dict[str, Any]:
        event_id = parse_text(data.get("event_id"), "event_id", 80, required=True)
        scroll = (0 if data.get("scroll_pct") in (None, "")
                  else parse_int(data.get("scroll_pct"), "scroll_pct", 0, 100))
        dwell = (0 if data.get("dwell_seconds") in (None, "")
                 else parse_int(data.get("dwell_seconds"), "dwell_seconds", 0, 3600))
        now = utc_now()
        self.get_learning(item_id, actor, patient_id)
        with self.connect() as db:
            existing_event = db.execute("SELECT event_id FROM read_event_ids WHERE event_id=?", (event_id,)).fetchone()
            row = db.execute("SELECT * FROM learning_reads WHERE item_id=? AND patient_id=?",
                             (item_id, patient_id)).fetchone()
            if existing_event:
                current = dict(row) if row else {"item_id": item_id, "patient_id": patient_id, "read_count": 0}
                current.update({"recorded": True, "duplicate": True, "notice": READ_NOTICE,
                                "synthetic_notice": SYNTHETIC_NOTICE})
                return current
            db.execute("INSERT INTO read_event_ids(event_id, received_at) VALUES(?,?)", (event_id, now))
            first = row is None
            if first:
                db.execute(
                    "INSERT INTO learning_reads(item_id,patient_id,first_read_at,last_read_at,read_count,"
                    "max_scroll_pct,dwell_seconds) VALUES(?,?,?,?,1,?,?)",
                    (item_id, patient_id, now, now, scroll, dwell))
            else:
                db.execute(
                    "UPDATE learning_reads SET last_read_at=?, read_count=read_count+1, "
                    "max_scroll_pct=MAX(max_scroll_pct,?), dwell_seconds=dwell_seconds+? "
                    "WHERE item_id=? AND patient_id=?",
                    (now, scroll, dwell, item_id, patient_id))
            if first:
                self._outbox(db, "learning.first_open", "learning", item_id, patient_id,
                             {"item_id": item_id, "patient_id": patient_id})
            self.audit(db, actor, "learning_read_event", "learning", item_id)
            stored = dict(db.execute("SELECT * FROM learning_reads WHERE item_id=? AND patient_id=?",
                                     (item_id, patient_id)).fetchone())
        stored.update({"recorded": True, "duplicate": False, "notice": READ_NOTICE,
                       "synthetic_notice": SYNTHETIC_NOTICE})
        return stored

    def list_notifications(self, patient_id: int, actor: str) -> list[dict[str, Any]]:
        labels = {
            "result": "A new result is available",
            "learning": "A new learning item is available",
            "notice": "A new notice is available",
        }
        with self.connect() as db:
            rows = [dict(r) for r in db.execute(
                "SELECT notification_id, patient_id, kind, created_at, read_at FROM notifications "
                "WHERE patient_id=? ORDER BY notification_id DESC", (patient_id,))]
            self.audit(db, actor, "list_notifications", "notification", None, {"results": len(rows)})
        for row in rows:
            row["text"] = labels.get(row["kind"], "A new item is available")
            row["notice"] = SYNTHETIC_NOTICE
        return rows

    def ack_notification(self, notification_id: int, patient_id: int, actor: str) -> dict[str, Any]:
        with self.connect() as db:
            cur = db.execute(
                "UPDATE notifications SET read_at=? WHERE notification_id=? AND patient_id=? AND read_at IS NULL",
                (utc_now(), notification_id, patient_id))
            if not cur.rowcount:
                raise NotFound(f"No notification found for id {notification_id}")
            self.audit(db, actor, "ack_notification", "notification", notification_id)
            return dict(db.execute("SELECT notification_id, kind, created_at, read_at FROM notifications "
                                   "WHERE notification_id=?", (notification_id,)).fetchone())

    def put_care_team(self, data: dict[str, Any], actor: str) -> dict[str, Any]:
        provider_id = parse_int(data.get("provider_id"), "provider_id", 1)
        patient_id = self.resolve_patient_ref(data.get("patient_ref"), data.get("patient_id"))
        active = 0 if data.get("active") in {False, "0", "false"} else 1
        with self.connect() as db:
            self._require_role(db, provider_id, "provider", "provider_id")
            db.execute(
                "INSERT INTO care_team(provider_id,patient_id,active,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(provider_id, patient_id) DO UPDATE SET active=excluded.active, "
                "updated_at=excluded.updated_at",
                (provider_id, patient_id, active, utc_now()))
            self.audit(db, actor, "put_care_team", "person", patient_id,
                       {"provider_id": provider_id, "active": active})
        return {"provider_id": provider_id, "patient_id": patient_id, "active": bool(active)}

    def staff_may_see_patient(self, principal: Any, patient_id: int) -> bool:
        if principal.role == "admin" or principal.principal_type != "staff":
            return True
        if os.environ.get("VISITTRAY_ENFORCE_CARE_TEAM", "0") not in {"1", "true", "yes", "on"}:
            return True
        if principal.subject_person_id is None:
            return True
        with self.connect() as db:
            row = db.execute(
                "SELECT 1 FROM care_team WHERE provider_id=? AND patient_id=? AND active=1",
                (principal.subject_person_id, patient_id)).fetchone()
        return row is not None

    def poll_events(self, after: Any, limit: Any, actor: str) -> dict[str, Any]:
        after_id = 0 if after in (None, "") else parse_int(after, "after", 0)
        limit_n = parse_int(limit if limit not in (None, "") else 100, "limit", 1, 500)
        with self.connect() as db:
            rows = [dict(r) for r in db.execute(
                "SELECT event_id, event_type, entity_type, entity_id, patient_id, payload, created_at "
                "FROM event_outbox WHERE event_id>? ORDER BY event_id LIMIT ?", (after_id, limit_n))]
            self.audit(db, actor, "poll_events", "event", None, {"results": len(rows)})
        for row in rows:
            row["payload"] = json.loads(row["payload"])
        return {"events": rows, "next_after": rows[-1]["event_id"] if rows else after_id}

    def lookup_idempotency(self, key: str, actor: str, route: str, body: dict[str, Any]) -> tuple[int, Any] | None:
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
        with self.connect() as db:
            row = db.execute(
                "SELECT body_sha256, status, response FROM idempotency_keys WHERE key=? AND actor=? AND route=?",
                (key, actor, route)).fetchone()
        if not row:
            return None
        if row["body_sha256"] != digest:
            raise BadRequest("idempotency key reused with a different body")
        return row["status"], json.loads(row["response"])

    def store_idempotency(self, key: str, actor: str, route: str, body: dict[str, Any],
                          status: int, response: Any) -> None:
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
        with self.connect() as db:
            db.execute(
                "INSERT INTO idempotency_keys(key,actor,route,body_sha256,status,response,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (key, actor, route, digest, status, json.dumps(response, default=str), utc_now()))

