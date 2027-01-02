-- Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
-- Migration 0001: record the current schema as version 1. No table changes.
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    applied_at TEXT NOT NULL
);
