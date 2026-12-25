"""JSON API routes for Visittray."""
from __future__ import annotations

from typing import Any

from .core import JSONHandler, Principal, parse_int, route
from .service import Visittray as PC

Q = dict[str, str]
B = dict[str, Any]


def _id(params: Q, key: str) -> int:
    return parse_int(params[key], key, 1)


def _opt(q: Q, key: str) -> int | None:
    return parse_int(q[key], key, 1) if q.get(key) else None


def search_people(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.search_people(p.actor, q.get("role") or None, q.get("first_name", ""), q.get("last_name", ""),
                                q.get("mrn", ""), q.get("limit", "50"))


def get_person(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.person(_id(params, "person_id"), p.actor)


def create_person(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 201, s.create_person(b, p.actor)


def add_specialization(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 201, s.add_specialization(b.get("short_name"), b.get("description", ""), p.actor)


def assign_specialization(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.assign_specialization(_id(params, "person_id"),
                                        parse_int(b.get("specialization_id"), "specialization_id", 1), p.actor)


def list_appointments(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.list_appointments(p.actor, _opt(q, "patient_id"), _opt(q, "provider_id"), q.get("limit", "500"))


def create_appointment(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 201, s.create_appointment(b, p.actor)


def list_documents(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.list_documents(p.actor, _opt(q, "patient_id"), _opt(q, "provider_id"), q.get("limit", "100"))


def get_document(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.get_document(_id(params, "document_id"), p.actor)


def create_document(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 201, s.create_document(b, p.actor)


def decide(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.decide_request(_id(params, "document_id"), b.get("decision"),
                                 parse_int(b.get("decided_by"), "decided_by", 1), p.actor)


def list_reviews(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.list_reviews(p.actor, q.get("status", "open"), q.get("limit", "100"))


def get_review(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.get_review(_id(params, "review_id"), p.actor)


def add_review(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 201, s.add_review(b, p.actor)


def resolve_review(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.resolve_review(_id(params, "review_id"), p.actor)


def audit(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.audit_events(q.get("entity_type") or None, q.get("entity_id") or None, q.get("limit", "100"))


PID, DID, RID = (r"(?P<person_id>[0-9]{1,12})", r"(?P<document_id>[0-9]{1,12})", r"(?P<review_id>[0-9]{1,12})")


class Handler(JSONHandler):
    routes = (
        route("GET", r"/people", "read", search_people),
        route("POST", r"/people", "write", create_person),
        route("GET", rf"/people/{PID}", "read", get_person),
        route("POST", r"/specializations", "write", add_specialization),
        route("POST", rf"/providers/{PID}/specializations", "write", assign_specialization),
        route("GET", r"/appointments", "read", list_appointments),
        route("POST", r"/appointments", "write", create_appointment),
        route("GET", r"/documents", "read", list_documents),
        route("POST", r"/documents", "write", create_document),
        route("GET", rf"/documents/{DID}", "read", get_document),
        route("POST", rf"/documents/{DID}/request-decision", "write", decide),
        route("GET", r"/reviews", "read", list_reviews),
        route("POST", r"/reviews", "write", add_review),
        route("GET", rf"/reviews/{RID}", "read", get_review),
        route("POST", rf"/reviews/{RID}/resolve", "write", resolve_review),
        route("GET", r"/audit", "admin", audit),
    )
