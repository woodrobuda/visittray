# Copyright 2026 Roy Woods
"""Forward-only numbered SQL migrations shared by the Python service and documented for Rust."""
from __future__ import annotations

import hashlib
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .core import utc_now

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def migration_files() -> list[Path]:
    files = sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql"))
    if not files:
        raise RuntimeError("no migration files found")
    return files


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _staff_expiry(now: str) -> str:
    days = 30
    try:
        import os
        days = int(os.environ.get("VISITTRAY_STAFF_TOKEN_MAX_DAYS", "30"))
    except ValueError:
        days = 30
    days = max(1, min(days, 30))
    return (_parse_ts(now) + timedelta(days=days)).astimezone(timezone.utc).isoformat()


def backup_database(database: str) -> Path | None:
    path = Path(database)
    if not path.is_file() or path.stat().st_size == 0:
        return None
    stamp = utc_now().replace(":", "").replace("+", "Z")
    dest = path.with_name(f"{path.name}.pre-migrate-{stamp}")
    shutil.copy2(path, dest)
    return dest


def apply_migrations(db: sqlite3.Connection, database: str) -> None:
    """Apply pending numbered SQL files. Detects checksum drift. Backs up once before the first upgrade."""
    files = migration_files()
    db.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, name TEXT NOT NULL, sha256 TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    applied = {int(r[0]): (r[1], r[2]) for r in db.execute("SELECT version, name, sha256 FROM schema_migrations")}
    pending = []
    for path in files:
        version = int(path.name.split("_", 1)[0])
        digest = _sha256(path)
        if version in applied:
            prev_name, prev_hash = applied[version]
            if prev_hash != digest or prev_name != path.name:
                raise RuntimeError(f"migration drift detected for {path.name}")
            continue
        pending.append((version, path, digest))
    if not pending:
        return
    if applied or _has_user_tables(db):
        backup_database(database)
    now = utc_now()
    for version, path, digest in pending:
        if version == 2:
            db.execute(
                "CREATE TABLE IF NOT EXISTS people ("
                "person_id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL DEFAULT 'patient')"
            )
        if version == 4:
            db.execute(
                "CREATE TABLE IF NOT EXISTS documents ("
                "document_id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER, provider_id INTEGER, "
                "created_at TEXT, document_type TEXT, summary TEXT, referring_provider TEXT, other_provider TEXT)"
            )
        db.executescript(path.read_text(encoding="utf-8"))
        if version == 2:
            expiry = _staff_expiry(now)
            db.execute(
                "UPDATE api_tokens SET expires_at=? WHERE expires_at IS NULL AND revoked_at IS NULL",
                (expiry,),
            )
        db.execute(
            "INSERT INTO schema_migrations(version, name, sha256, applied_at) VALUES(?,?,?,?)",
            (version, path.name, digest, now),
        )


def _has_user_tables(db: sqlite3.Connection) -> bool:
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name NOT IN ('schema_migrations') LIMIT 1"
    ).fetchone()
    return row is not None
