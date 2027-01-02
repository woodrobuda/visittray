# Copyright 2026 Roy Woods
"""Bridge between the web UI and the existing JSON API route table (identical across the stdlib repos).

The UI never queries tables for application data itself: every page and action invokes the API route that
serves the same method and path, with the signed-in principal, so role requirements, validation and audit
logging are exactly those of the API.
"""
from __future__ import annotations

from typing import Any

from . import webui as ui
from .core import JSONHandler, NotFound, Principal, SQLiteStore


class ApiBridge:
    def __init__(self, service: SQLiteStore, handler: type[JSONHandler]) -> None:
        self.service = service
        self.handler = handler

    def call(self, user: ui.UIUser, method: str, path: str, query: dict[str, str] | None = None,
             body: dict[str, Any] | None = None) -> Any:
        """Invoke the API route for ``method path`` as ``user``; raises Forbidden if the role is too low."""
        extra = dict(user.extra)
        principal = Principal(user.actor, user.role, extra["token_id"],
                              extra.get("principal_type", "staff"),
                              extra.get("subject_person_id"))
        for route in self.handler.routes:
            match = route.pattern.fullmatch(path)
            if route.method == method and match:
                principal.require(route.role)
                return route.func(self.service, principal, match.groupdict(), query or {}, body or {})[1]
        raise NotFound("route not found")

    def authenticate(self, token: str) -> ui.UIUser | None:
        """Sign-in uses the same bearer tokens as the API (``create-token``)."""
        principal = self.service.authenticate(token)
        if principal is None or principal.principal_type != "staff":
            return None
        return ui.UIUser(principal.actor, principal.role, extra=(
            ("token_id", principal.token_id),
            ("principal_type", principal.principal_type),
            ("subject_person_id", principal.subject_person_id),
        ))

    def revalidate(self, user: ui.UIUser) -> bool:
        """Ends a UI session as soon as its token is revoked or its role changes."""
        with self.service.connect() as db:
            row = db.execute(
                "SELECT role, principal_type, expires_at FROM api_tokens WHERE token_id=? AND revoked_at IS NULL",
                (dict(user.extra).get("token_id"),)).fetchone()
        if row is None or row["role"] != user.role or row["principal_type"] != "staff":
            return False
        from .core import utc_now
        return not (row["expires_at"] and row["expires_at"] <= utc_now())

    @staticmethod
    def audit_rows(events: list[dict[str, Any]]) -> list[list[Any]]:
        return [[e["created_at"], e["actor"], e["action"], f"{e['entity_type']} {e['entity_id'] or ''}".strip(),
                 ", ".join(f"{k}={v}" for k, v in sorted(e["details"].items()))] for e in events]
