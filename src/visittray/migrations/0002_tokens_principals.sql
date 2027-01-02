-- Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
-- Migration 0002: principal-bound tokens, expiry, refresh rotation, enrollment codes.
-- SQLite cannot alter a CHECK constraint, so api_tokens is rebuilt.

CREATE TABLE api_tokens_v2 (
    token_id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('read','write','admin')),
    principal_type TEXT NOT NULL DEFAULT 'staff' CHECK(principal_type IN ('staff','patient','service')),
    subject_person_id INTEGER REFERENCES people(person_id),
    scopes TEXT NOT NULL DEFAULT '',
    token_sha256 TEXT NOT NULL UNIQUE,
    token_kind TEXT NOT NULL DEFAULT 'access' CHECK(token_kind IN ('access','refresh')),
    created_at TEXT NOT NULL,
    expires_at TEXT,
    last_used_at TEXT,
    revoked_at TEXT,
    parent_token_id INTEGER REFERENCES api_tokens_v2(token_id),
    chain_id TEXT NOT NULL DEFAULT '',
    device_label TEXT NOT NULL DEFAULT '',
    legacy INTEGER NOT NULL DEFAULT 0,
    CHECK(principal_type != 'patient' OR (subject_person_id IS NOT NULL AND role != 'admin')),
    CHECK(principal_type != 'service' OR role != 'admin')
);

INSERT INTO api_tokens_v2(
    token_id, actor, role, principal_type, token_sha256, token_kind, created_at, revoked_at, legacy
)
SELECT token_id, actor, role, 'staff', token_sha256, 'access', created_at, revoked_at, 1
FROM api_tokens;

DROP TABLE api_tokens;
ALTER TABLE api_tokens_v2 RENAME TO api_tokens;

CREATE INDEX IF NOT EXISTS ix_api_tokens_chain ON api_tokens(chain_id);
CREATE INDEX IF NOT EXISTS ix_api_tokens_subject ON api_tokens(subject_person_id);

CREATE TABLE IF NOT EXISTS enrollment_codes (
    code_id INTEGER PRIMARY KEY AUTOINCREMENT,
    code_sha256 TEXT NOT NULL UNIQUE,
    person_id INTEGER NOT NULL REFERENCES people(person_id),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0
);
