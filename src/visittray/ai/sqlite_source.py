# Copyright 2026 Roy Woods
# Shared by the SQLite-based repositories (clinquiry, aliastry, casendex, visittray).
"""Read-only SQLite access for the AI layer.

Connections are opened with ``mode=ro`` and ``PRAGMA query_only=ON`` and are always rolled back, so
the AI layer cannot write even if a tool had a bug. Application read-audit rows are therefore not
written for AI reads; the AI audit log (ai/audit.py) records every AI tool call instead.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .security import PrincipalResolver
from .tools import Principal, ToolError

DEFAULT_ROLE_MAP: Mapping[str, str] = {"read": "viewer", "write": "analyst", "admin": "analyst"}


class ReadOnlySQLite:
    def __init__(self, database: str | Path) -> None:
        path = Path(database).expanduser().resolve()
        if not path.is_file():
            raise ValueError(f"database not found: {path.name}")
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True, timeout=20)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            yield db
        finally:
            db.rollback()
            db.close()

    def rows(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        try:
            with self.connect() as db:
                return [dict(r) for r in db.execute(sql, tuple(params))]
        except sqlite3.Error as exc:
            raise ToolError(f"database query failed ({type(exc).__name__})") from exc

    def one(self, sql: str, params: Sequence[Any] = (), missing: str = "not found") -> dict[str, Any]:
        found = self.rows(sql, params)
        if not found:
            raise ToolError(missing)
        return found[0]

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        found = self.rows(sql, params)
        return next(iter(found[0].values())) if found else None


def app_token_resolver(source: ReadOnlySQLite, role_map: Mapping[str, str] = DEFAULT_ROLE_MAP) -> PrincipalResolver:
    """Reuse the application's own API tokens (api_tokens table, SHA-256 digests) for AI access."""

    def resolve(token: str, channel: str) -> Principal | None:
        if not token or len(token) > 256:
            return None
        digest = hashlib.sha256(token.encode()).hexdigest()
        try:
            found = source.rows(
                "SELECT actor, role, principal_type, expires_at, token_kind FROM api_tokens "
                "WHERE token_sha256=? AND revoked_at IS NULL", (digest,)
            )
        except ToolError:
            return None
        if not found or found[0]["role"] not in role_map:
            return None
        row = found[0]
        if row.get("token_kind") not in (None, "access"):
            return None
        if row.get("principal_type") not in (None, "staff"):
            return None
        expires = row.get("expires_at")
        if expires:
            from datetime import datetime, timezone
            try:
                if datetime.fromisoformat(str(expires).replace("Z", "+00:00")) <= datetime.now(timezone.utc):
                    return None
            except ValueError:
                return None
        return Principal(f"app:{row['actor']}", role_map[row["role"]], channel)

    return resolve
