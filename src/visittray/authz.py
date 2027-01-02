# Copyright 2026 Roy Woods
"""Object authorization for patient principals. Denied object access returns 404."""
from __future__ import annotations

from typing import Any

from .core import Forbidden, NotFound, Principal, SQLiteStore

PATIENT_DOCUMENT_TYPES = frozenset({"patient-message", "patient-check-in"})
PATIENT_ROUTES = frozenset({
    ("GET", "/me"),
    ("POST", "/auth/logout"),
    ("GET", "/people"),
    ("GET", "/people/{id}"),
    ("GET", "/appointments"),
    ("GET", "/documents"),
    ("POST", "/documents"),
    ("GET", "/documents/{id}"),
    ("POST", "/documents/{id}/read-events"),
})


def require_staff_route(principal: Principal) -> None:
    if principal.is_patient:
        raise Forbidden("staff principal required")


def scoped_patient_id(principal: Principal, requested: int | None) -> int | None:
    """Force the subject patient id for patient tokens; ignore a differing client value."""
    if principal.is_patient:
        return principal.subject_person_id
    return requested


def ensure_person_visible(store: SQLiteStore, principal: Principal, person_id: int) -> None:
    if principal.is_patient and person_id != principal.subject_person_id:
        _audit_denied(store, principal, "person", person_id)
        raise NotFound(f"No person found for id {person_id}")


def ensure_document_visible(store: SQLiteStore, principal: Principal, document_id: int) -> dict[str, Any]:
    with store.connect() as db:
        row = db.execute("SELECT document_id, patient_id, visibility FROM documents WHERE document_id=?",
                         (document_id,)).fetchone()
    if row is None:
        raise NotFound(f"No document found for id {document_id}")
    if principal.is_patient and (row["patient_id"] != principal.subject_person_id or row["visibility"] != "patient"):
        _audit_denied(store, principal, "document", document_id)
        raise NotFound(f"No document found for id {document_id}")
    return dict(row)


def ensure_patient_visible(store: SQLiteStore, principal: Principal, patient_id: int) -> None:
    if principal.is_patient and patient_id != principal.subject_person_id:
        _audit_denied(store, principal, "person", patient_id)
        raise NotFound(f"No person found for id {patient_id}")
    with store.connect() as db:
        row = db.execute("SELECT role FROM people WHERE person_id=?", (patient_id,)).fetchone()
    if row is None:
        raise NotFound(f"No person found for id {patient_id}")


def _audit_denied(store: SQLiteStore, principal: Principal, entity_type: str, entity_id: Any) -> None:
    with store.connect() as db:
        store.audit(db, principal.actor, "access_denied", entity_type, entity_id,
                    {"principal_type": principal.principal_type, "token_id": principal.token_id})
