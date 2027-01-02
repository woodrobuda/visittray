-- Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
-- Migration 0004: released pathway items, learning, notifications, outbox, care team, identity map.

ALTER TABLE documents ADD COLUMN visibility TEXT NOT NULL DEFAULT 'staff';
ALTER TABLE documents ADD COLUMN released_at TEXT;
ALTER TABLE documents ADD COLUMN released_by TEXT;
ALTER TABLE documents ADD COLUMN source_system TEXT;
ALTER TABLE documents ADD COLUMN external_ref TEXT;
ALTER TABLE documents ADD COLUMN content_sha256 TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS uq_documents_external
    ON documents(source_system, external_ref) WHERE external_ref IS NOT NULL;

CREATE TABLE IF NOT EXISTS learning_items (
    item_id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES people(person_id),
    external_ref TEXT NOT NULL,
    slug TEXT NOT NULL,
    revision INTEGER NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    body_sha256 TEXT NOT NULL,
    due_at TEXT,
    status TEXT NOT NULL DEFAULT 'assigned' CHECK(status IN ('assigned','withdrawn','recalled')),
    delivered_at TEXT NOT NULL,
    UNIQUE(patient_id, external_ref)
);

CREATE TABLE IF NOT EXISTS learning_reads (
    item_id INTEGER NOT NULL REFERENCES learning_items(item_id),
    patient_id INTEGER NOT NULL,
    first_read_at TEXT NOT NULL,
    last_read_at TEXT NOT NULL,
    read_count INTEGER NOT NULL DEFAULT 0,
    max_scroll_pct INTEGER NOT NULL DEFAULT 0,
    dwell_seconds INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (item_id, patient_id)
);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES people(person_id),
    kind TEXT NOT NULL,
    ref TEXT NOT NULL,
    created_at TEXT NOT NULL,
    read_at TEXT,
    UNIQUE(patient_id, kind, ref)
);

CREATE TABLE IF NOT EXISTS event_outbox (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    patient_id INTEGER,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    key TEXT NOT NULL,
    actor TEXT NOT NULL,
    route TEXT NOT NULL,
    body_sha256 TEXT NOT NULL,
    status INTEGER NOT NULL,
    response TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (key, actor, route)
);

CREATE TABLE IF NOT EXISTS care_team (
    provider_id INTEGER NOT NULL REFERENCES people(person_id),
    patient_id INTEGER NOT NULL REFERENCES people(person_id),
    active INTEGER NOT NULL DEFAULT 1,
    source TEXT NOT NULL DEFAULT 'staffmissive',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider_id, patient_id)
);

CREATE TABLE IF NOT EXISTS identity_map (
    external_ref TEXT PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES people(person_id),
    source_system TEXT NOT NULL DEFAULT 'staffmissive',
    note TEXT NOT NULL DEFAULT 'Static synthetic placeholder for a later identity service'
);
