"""Patient communication service on SQLite.

Hardened successor of visittray (ZIP E). Fixes: ``create_person`` failed for
the README's own example because omitted optional fields were inserted as NULL into NOT NULL
columns (E-7); provider requests/decisions now validate that the people involved are providers;
document text helpers no longer interpolate table names; the shared core fixes connection leaks,
unbounded bodies, the spoofable actor and unaudited reads (E-8).
"""
from __future__ import annotations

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
            cur = db.execute(
                "INSERT INTO documents(patient_id,provider_id,created_at,document_type,summary,referring_provider,"
                "other_provider) VALUES(?,?,?,?,?,?,?)",
                (patient_id, provider_id, doc_date, doc_type, parse_text(data.get("summary"), "summary", 2000),
                 parse_text(data.get("referring_provider"), "referring_provider", 200),
                 parse_text(data.get("other_provider"), "other_provider", 200)))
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
                       limit: Any = 100) -> list[dict[str, Any]]:
        limit = parse_int(limit, "limit", 1, 500)
        with self.connect() as db:
            ids = [r[0] for r in db.execute(
                "SELECT document_id FROM documents WHERE (? IS NULL OR patient_id=?) AND (? IS NULL OR provider_id=?) "
                "ORDER BY created_at DESC LIMIT ?", (patient_id, patient_id, provider_id, provider_id, limit))]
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
