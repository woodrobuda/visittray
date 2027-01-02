-- Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
-- Migration 0003: content-free document read events.

CREATE TABLE IF NOT EXISTS document_reads (
    document_id INTEGER NOT NULL REFERENCES documents(document_id),
    patient_id INTEGER NOT NULL,
    first_read_at TEXT NOT NULL,
    last_read_at TEXT NOT NULL,
    read_count INTEGER NOT NULL DEFAULT 0,
    max_scroll_pct INTEGER NOT NULL DEFAULT 0,
    dwell_seconds INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (document_id, patient_id)
);

CREATE TABLE IF NOT EXISTS read_event_ids (
    event_id TEXT PRIMARY KEY,
    received_at TEXT NOT NULL
);
