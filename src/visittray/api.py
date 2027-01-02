"""JSON API routes for Visittray."""
from __future__ import annotations

from typing import Any

from .authz import (
    PATIENT_DOCUMENT_TYPES,
    ensure_document_visible,
    ensure_patient_visible,
    ensure_person_visible,
    require_staff_route,
    scoped_patient_id,
)
from .core import BadRequest, Forbidden, JSONHandler, NotFound, Principal, parse_int, parse_text, route
from .service import Visittray as PC

Q = dict[str, str]
B = dict[str, Any]


def _id(params: Q, key: str) -> int:
    return parse_int(params[key], key, 1)


def _opt(q: Q, key: str) -> int | None:
    return parse_int(q[key], key, 1) if q.get(key) else None


def enroll(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.enroll(b.get("code"), b.get("device_label", ""))


def refresh_session(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.refresh_session(b.get("refresh_token"))


def logout(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.logout(p.chain_id, p.actor)


def me(s: PC, p: Principal, params: Q, q: Q, b: B):
    return 200, s.me(p)


def create_enrollment(s: PC, p: Principal, params: Q, q: Q, b: B):
    p.require_staff()
    return 201, s.create_enrollment(b.get("person_id"), p.actor, b.get("ttl_hours"))


def search_people(s: PC, p: Principal, params: Q, q: Q, b: B):
    if p.is_patient:
        person = s.person(p.subject_person_id or 0, p.actor)
        return 200, [person]
    require_staff_route(p)
    return 200, s.search_people(p.actor, q.get("role") or None, q.get("first_name", ""), q.get("last_name", ""),
                                q.get("mrn", ""), q.get("limit", "50"))


def get_person(s: PC, p: Principal, params: Q, q: Q, b: B):
    person_id = _id(params, "person_id")
    ensure_person_visible(s, p, person_id)
    return 200, s.person(person_id, p.actor)


def create_person(s: PC, p: Principal, params: Q, q: Q, b: B):
    require_staff_route(p)
    return 201, s.create_person(b, p.actor)


def add_specialization(s: PC, p: Principal, params: Q, q: Q, b: B):
    require_staff_route(p)
    return 201, s.add_specialization(b.get("short_name"), b.get("description", ""), p.actor)


def assign_specialization(s: PC, p: Principal, params: Q, q: Q, b: B):
    require_staff_route(p)
    return 200, s.assign_specialization(_id(params, "person_id"),
                                        parse_int(b.get("specialization_id"), "specialization_id", 1), p.actor)


def list_appointments(s: PC, p: Principal, params: Q, q: Q, b: B):
    patient_id = scoped_patient_id(p, _opt(q, "patient_id"))
    provider_id = None if p.is_patient else _opt(q, "provider_id")
    return 200, s.list_appointments(p.actor, patient_id, provider_id, q.get("limit", "500"))


def create_appointment(s: PC, p: Principal, params: Q, q: Q, b: B):
    require_staff_route(p)
    return 201, s.create_appointment(b, p.actor)


def _require_service(p: Principal, scope: str) -> None:
    if p.principal_type != "service" or scope not in (p.scopes or "").split():
        raise Forbidden("service scope required")


def _idempotent(s: PC, p: Principal, route_name: str, body: B, produce):
    headers = getattr(s, "request_headers", {}) or {}
    key = headers.get("Idempotency-Key") or headers.get("idempotency-key") or body.get("idempotency_key")
    if key:
        found = s.lookup_idempotency(str(key), p.actor, route_name, body)
        if found:
            return found
    status, result = produce()
    if key:
        s.store_idempotency(str(key), p.actor, route_name, body, status, result)
    return status, result


def list_documents(s: PC, p: Principal, params: Q, q: Q, b: B):
    patient_id = scoped_patient_id(p, _opt(q, "patient_id"))
    provider_id = None if p.is_patient else _opt(q, "provider_id")
    return 200, s.list_documents(p.actor, patient_id, provider_id, q.get("limit", "100"),
                                 released_only=p.is_patient)


def get_document(s: PC, p: Principal, params: Q, q: Q, b: B):
    document_id = _id(params, "document_id")
    ensure_document_visible(s, p, document_id)
    return 200, s.get_document(document_id, p.actor)


def create_document(s: PC, p: Principal, params: Q, q: Q, b: B):
    payload = dict(b)
    if p.is_patient:
        payload["patient_id"] = p.subject_person_id
        doc_type = parse_text(payload.get("document_type"), "document_type", 64, required=True)
        if doc_type not in PATIENT_DOCUMENT_TYPES:
            raise Forbidden("patients may only create patient-message or patient-check-in documents")
    else:
        require_staff_route(p)
    return 201, s.create_document(payload, p.actor)


def decide(s: PC, p: Principal, params: Q, q: Q, b: B):
    require_staff_route(p)
    return 200, s.decide_request(_id(params, "document_id"), b.get("decision"),
                                 parse_int(b.get("decided_by"), "decided_by", 1), p.actor)


def record_read_event(s: PC, p: Principal, params: Q, q: Q, b: B):
    p.require_patient()
    document_id = _id(params, "document_id")
    ensure_document_visible(s, p, document_id)
    if not b.get("event_id"):
        raise BadRequest("event_id is required")
    return 202, s.record_read_event(document_id, p.subject_person_id or 0, b, p.actor)


def engagement(s: PC, p: Principal, params: Q, q: Q, b: B):
    require_staff_route(p)
    patient_id = _id(params, "patient_id")
    ensure_patient_visible(s, p, patient_id)
    if not s.staff_may_see_patient(p, patient_id):
        raise NotFound(f"No person found for id {patient_id}")
    return 200, s.engagement(patient_id, p.actor)


def release_document(s: PC, p: Principal, params: Q, q: Q, b: B):
    require_staff_route(p)
    p.require("write")
    return 200, s.release_document(_id(params, "document_id"), p.actor)


def list_learning(s: PC, p: Principal, params: Q, q: Q, b: B):
    patient_id = scoped_patient_id(p, _opt(q, "patient_id"))
    if p.principal_type == "service":
        _require_service(p, "learning.read")
    return 200, s.list_learning(patient_id, p.actor)


def get_learning(s: PC, p: Principal, params: Q, q: Q, b: B):
    item_id = _id(params, "item_id")
    patient_id = p.subject_person_id if p.is_patient else None
    return 200, s.get_learning(item_id, p.actor, patient_id)


def learning_read(s: PC, p: Principal, params: Q, q: Q, b: B):
    p.require_patient()
    return 202, s.record_learning_read(_id(params, "item_id"), p.subject_person_id or 0, b, p.actor)


def list_notifications(s: PC, p: Principal, params: Q, q: Q, b: B):
    p.require_patient()
    return 200, s.list_notifications(p.subject_person_id or 0, p.actor)


def ack_notification(s: PC, p: Principal, params: Q, q: Q, b: B):
    p.require_patient()
    return 200, s.ack_notification(_id(params, "notification_id"), p.subject_person_id or 0, p.actor)


def ingest_document(s: PC, p: Principal, params: Q, q: Q, b: B):
    _require_service(p, "documents.write")
    return _idempotent(s, p, "POST /integrations/documents", b, lambda: (201, s.ingest_release(b, p.actor)))


def put_learning(s: PC, p: Principal, params: Q, q: Q, b: B):
    _require_service(p, "learning.write")
    ref = parse_text(params.get("external_ref"), "external_ref", 80, required=True)
    return _idempotent(s, p, f"PUT /integrations/learning-items/{ref}", b,
                       lambda: (200, s.put_learning_item(ref, b, p.actor)))


def put_care_team(s: PC, p: Principal, params: Q, q: Q, b: B):
    _require_service(p, "care_team.write")
    return 200, s.put_care_team(b, p.actor)


def put_identity(s: PC, p: Principal, params: Q, q: Q, b: B):
    _require_service(p, "people.write")
    return 200, s.put_identity(b.get("external_ref"), b.get("person_id"), p.actor)


def poll_events(s: PC, p: Principal, params: Q, q: Q, b: B):
    _require_service(p, "events.read")
    return 200, s.poll_events(q.get("after"), q.get("limit", "100"), p.actor)


def list_reviews(s: PC, p: Principal, params: Q, q: Q, b: B):
    require_staff_route(p)
    return 200, s.list_reviews(p.actor, q.get("status", "open"), q.get("limit", "100"))


def get_review(s: PC, p: Principal, params: Q, q: Q, b: B):
    require_staff_route(p)
    return 200, s.get_review(_id(params, "review_id"), p.actor)


def add_review(s: PC, p: Principal, params: Q, q: Q, b: B):
    require_staff_route(p)
    return 201, s.add_review(b, p.actor)


def resolve_review(s: PC, p: Principal, params: Q, q: Q, b: B):
    require_staff_route(p)
    return 200, s.resolve_review(_id(params, "review_id"), p.actor)


def audit(s: PC, p: Principal, params: Q, q: Q, b: B):
    require_staff_route(p)
    return 200, s.audit_events(q.get("entity_type") or None, q.get("entity_id") or None, q.get("limit", "100"))


PID, DID, RID = (r"(?P<person_id>[0-9]{1,12})", r"(?P<document_id>[0-9]{1,12})", r"(?P<review_id>[0-9]{1,12})")
PAT = r"(?P<patient_id>[0-9]{1,12})"
LID = r"(?P<item_id>[0-9]{1,12})"
NID = r"(?P<notification_id>[0-9]{1,12})"
EREF = r"(?P<external_ref>[A-Za-z0-9._-]{1,80})"


class Handler(JSONHandler):
    routes = (
        route("POST", r"/auth/enroll", "read", enroll, auth=False),
        route("POST", r"/auth/refresh", "read", refresh_session, auth=False),
        route("POST", r"/auth/logout", "read", logout),
        route("GET", r"/me", "read", me),
        route("POST", r"/admin/enrollments", "admin", create_enrollment),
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
        route("POST", rf"/documents/{DID}/read-events", "write", record_read_event),
        route("POST", rf"/documents/{DID}/release", "write", release_document),
        route("GET", rf"/patients/{PAT}/engagement", "read", engagement),
        route("GET", r"/learning", "read", list_learning),
        route("GET", rf"/learning/{LID}", "read", get_learning),
        route("POST", rf"/learning/{LID}/read-events", "write", learning_read),
        route("GET", r"/notifications", "read", list_notifications),
        route("POST", rf"/notifications/{NID}/ack", "read", ack_notification),
        route("POST", r"/integrations/documents", "write", ingest_document),
        route("PUT", rf"/integrations/learning-items/{EREF}", "write", put_learning),
        route("PUT", r"/integrations/care-team", "write", put_care_team),
        route("PUT", r"/integrations/identity-map", "write", put_identity),
        route("GET", r"/integrations/events", "read", poll_events),
        route("GET", r"/reviews", "read", list_reviews),
        route("POST", r"/reviews", "write", add_review),
        route("GET", rf"/reviews/{RID}", "read", get_review),
        route("POST", rf"/reviews/{RID}/resolve", "write", resolve_review),
        route("GET", r"/audit", "admin", audit),
    )
