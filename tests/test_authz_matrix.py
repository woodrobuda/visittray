# Copyright 2026 Roy Woods
"""Route-by-principal authorization matrix. CI gate for object access (IDOR)."""
from __future__ import annotations

from visittray.api import Handler

# Every Handler route must appear in COVERED. A missing route fails the gate.
COVERED = {
    ("GET", "/health"),
    ("POST", "/auth/enroll"),
    ("POST", "/auth/refresh"),
    ("POST", "/auth/logout"),
    ("GET", "/me"),
    ("POST", "/admin/enrollments"),
    ("GET", "/people"),
    ("POST", "/people"),
    ("GET", r"/people/(?P<person_id>[0-9]{1,12})"),
    ("POST", "/specializations"),
    ("POST", r"/providers/(?P<person_id>[0-9]{1,12})/specializations"),
    ("GET", "/appointments"),
    ("POST", "/appointments"),
    ("GET", "/documents"),
    ("POST", "/documents"),
    ("GET", r"/documents/(?P<document_id>[0-9]{1,12})"),
    ("POST", r"/documents/(?P<document_id>[0-9]{1,12})/request-decision"),
    ("POST", r"/documents/(?P<document_id>[0-9]{1,12})/read-events"),
    ("GET", r"/patients/(?P<patient_id>[0-9]{1,12})/engagement"),
    ("GET", "/reviews"),
    ("POST", "/reviews"),
    ("GET", r"/reviews/(?P<review_id>[0-9]{1,12})"),
    ("POST", r"/reviews/(?P<review_id>[0-9]{1,12})/resolve"),
    ("GET", "/audit"),
    ("POST", r"/documents/(?P<document_id>[0-9]{1,12})/release"),
    ("GET", "/learning"),
    ("GET", r"/learning/(?P<item_id>[0-9]{1,12})"),
    ("POST", r"/learning/(?P<item_id>[0-9]{1,12})/read-events"),
    ("GET", "/notifications"),
    ("POST", r"/notifications/(?P<notification_id>[0-9]{1,12})/ack"),
    ("POST", "/integrations/documents"),
    ("PUT", r"/integrations/learning-items/(?P<external_ref>[A-Za-z0-9._-]{1,80})"),
    ("PUT", "/integrations/care-team"),
    ("PUT", "/integrations/identity-map"),
    ("GET", "/integrations/events"),
}

# Expected status by principal. Patient B must not observe patient A objects.
# 404 is required for cross-patient object access.
CASES = (
    ("GET", "/people", None, {"A": 200, "B": 200, "read": 200, "write": 200, "admin": 200}),
    ("POST", "/people", "person", {"A": 403, "B": 403, "read": 403, "write": 201, "admin": 201}),
    ("GET", "/people/{own}", None, {"A": 200, "B": 200, "read": 200, "write": 200, "admin": 200}),
    ("GET", "/people/{other}", None, {"A": 404, "B": 404, "read": 200, "write": 200, "admin": 200}),
    ("POST", "/specializations", "spec", {"A": 403, "B": 403, "read": 403, "write": 201, "admin": 201}),
    ("POST", "/providers/{provider}/specializations", "assign",
     {"A": 403, "B": 403, "read": 403, "write": 200, "admin": 200}),
    ("GET", "/appointments", None, {"A": 200, "B": 200, "read": 200, "write": 200, "admin": 200}),
    ("POST", "/appointments", "appointment", {"A": 403, "B": 403, "read": 403, "write": 201, "admin": 201}),
    ("GET", "/documents", None, {"A": 200, "B": 200, "read": 200, "write": 200, "admin": 200}),
    ("POST", "/documents", "document", {"A": 201, "B": 201, "read": 403, "write": 201, "admin": 201}),
    ("GET", "/documents/{own_doc}", None, {"A": 200, "B": 200, "read": 200, "write": 200, "admin": 200}),
    ("GET", "/documents/{other_doc}", None, {"A": 404, "B": 404, "read": 200, "write": 200, "admin": 200}),
    ("POST", "/documents/{own_doc}/request-decision", "decision",
     {"A": 403, "B": 403, "read": 403, "write": 200, "admin": 200}),
    ("POST", "/documents/{own_doc}/read-events", "read_event",
     {"A": 202, "B": 202, "read": 403, "write": 403, "admin": 403}),
    ("POST", "/documents/{other_doc}/read-events", "read_event_other",
     {"A": 404, "B": 404, "read": 403, "write": 403, "admin": 403}),
    ("GET", "/patients/{own}/engagement", None, {"A": 403, "B": 403, "read": 200, "write": 200, "admin": 200}),
    ("GET", "/patients/{other}/engagement", None, {"A": 403, "B": 403, "read": 200, "write": 200, "admin": 200}),
    ("GET", "/reviews", None, {"A": 403, "B": 403, "read": 200, "write": 200, "admin": 200}),
    ("POST", "/reviews", "review", {"A": 403, "B": 403, "read": 403, "write": 201, "admin": 201}),
    ("GET", "/reviews/{review}", None, {"A": 403, "B": 403, "read": 200, "write": 200, "admin": 200}),
    ("POST", "/reviews/{review}/resolve", "resolve",
     {"A": 403, "B": 403, "read": 403, "write": 200, "admin": 200}),
    ("GET", "/audit", None, {"A": 403, "B": 403, "read": 403, "write": 403, "admin": 200}),
    ("GET", "/me", None, {"A": 200, "B": 200, "read": 200, "write": 200, "admin": 200}),
    ("POST", "/admin/enrollments", "enrollment", {"A": 403, "B": 403, "read": 403, "write": 403, "admin": 201}),
    ("GET", "/learning", None, {"A": 200, "B": 200, "read": 200, "write": 200, "admin": 200}),
    ("GET", "/notifications", None, {"A": 200, "B": 200, "read": 403, "write": 403, "admin": 403}),
    ("POST", "/integrations/documents", "ingest", {"A": 403, "B": 403, "read": 403, "write": 403, "admin": 403}),
    ("GET", "/integrations/events", None, {"A": 403, "B": 403, "read": 403, "write": 403, "admin": 403}),
    ("POST", "/documents/{own_doc}/release", "release", {"A": 403, "B": 403, "read": 403, "write": 200, "admin": 200}),
)


def _live_routes() -> set[tuple[str, str]]:
    found = {("GET", "/health")}
    for item in Handler.routes:
        found.add((item.method, item.pattern.pattern))
    return found


def test_matrix_covers_every_route():
    missing = _live_routes() - COVERED
    extra = COVERED - _live_routes()
    assert not missing, f"routes missing from the authorization matrix: {sorted(missing)}"
    assert not extra, f"matrix lists unknown routes: {sorted(extra)}"


def _seed(api):
    w = api.tokens["write"]
    admin = api.tokens["admin"]
    a = api.call("POST", "/people", {"first_name": "Ada", "last_name": "Patient"}, token=w)[1]["person_id"]
    b = api.call("POST", "/people", {"first_name": "Bea", "last_name": "Patient"}, token=w)[1]["person_id"]
    provider = api.call("POST", "/people", {"role": "provider", "first_name": "Pat", "last_name": "Provider"},
                        token=w)[1]["person_id"]
    spec = api.call("POST", "/specializations", {"short_name": "BASE"}, token=w)[1]["specialization_id"]
    api.call("POST", "/appointments", {"appointment_id": "APT-A", "patient_id": a, "provider_id": provider,
                                       "starts_at": "2026-12-01T09:00:00Z"}, token=w)
    api.call("POST", "/appointments", {"appointment_id": "APT-B", "patient_id": b, "provider_id": provider,
                                       "starts_at": "2026-12-02T09:00:00Z"}, token=w)
    doc_a = api.call("POST", "/documents", {"patient_id": a, "provider_id": provider, "document_type": "visit-summary",
                                            "summary": "A", "text": "alpha", "requested_by": provider}, token=w)[1]
    doc_b = api.call("POST", "/documents", {"patient_id": b, "provider_id": provider, "document_type": "visit-summary",
                                            "summary": "B", "text": "beta", "requested_by": provider}, token=w)[1]
    api.call("POST", f"/documents/{doc_a['document_id']}/release", {}, token=w)
    api.call("POST", f"/documents/{doc_b['document_id']}/release", {}, token=w)
    review = api.call("POST", "/reviews", {"summary": "unlinked"}, token=w)[1]
    code_a = api.call("POST", "/admin/enrollments", {"person_id": a}, token=admin)[1]["code"]
    code_b = api.call("POST", "/admin/enrollments", {"person_id": b}, token=admin)[1]["code"]
    tok_a = api.call("POST", "/auth/enroll", {"code": code_a})[1]
    tok_b = api.call("POST", "/auth/enroll", {"code": code_b})[1]
    return {
        "a": a, "b": b, "provider": provider, "spec": spec,
        "doc_a": doc_a["document_id"], "doc_b": doc_b["document_id"],
        "review": review["review_id"],
        "tokens": {"A": tok_a["access_token"], "B": tok_b["access_token"],
                   "read": api.tokens["read"], "write": api.tokens["write"], "admin": admin},
        "refresh": {"A": tok_a["refresh_token"], "B": tok_b["refresh_token"]},
    }


def _ids(seed, actor):
    if actor == "B":
        return seed["b"], seed["a"], seed["doc_b"], seed["doc_a"]
    return seed["a"], seed["b"], seed["doc_a"], seed["doc_b"]


def test_open_auth_routes(api):
    assert api.call("GET", "/health")[0] == 200
    assert api.call("POST", "/auth/enroll", {"code": "XXXX-XXXX-XXXX"})[0] == 400
    assert api.call("POST", "/auth/refresh", {"refresh_token": "nope"})[0] == 400
    assert api.call("GET", "/people")[0] == 401


def test_authorization_matrix(api):
    seed = _seed(api)
    counter = {"n": 0}

    def nxt() -> str:
        counter["n"] += 1
        return str(counter["n"])

    for method, template, kind, expected in CASES:
        for actor, want in expected.items():
            own, other, own_doc, other_doc = _ids(seed, actor)
            path = (template.replace("{own}", str(own)).replace("{other}", str(other))
                    .replace("{own_doc}", str(own_doc)).replace("{other_doc}", str(other_doc))
                    .replace("{provider}", str(seed["provider"])).replace("{review}", str(seed["review"])))
            body = None
            token = seed["tokens"][actor]
            if kind == "person":
                body = {"first_name": "New", "last_name": f"P{actor}{nxt()}"}
            elif kind == "spec":
                body = {"short_name": f"S{actor}{nxt()}"}
            elif kind == "assign":
                spec = api.call("POST", "/specializations", {"short_name": f"A{actor}{nxt()}"},
                                token=api.tokens["write"])[1]["specialization_id"]
                body = {"specialization_id": spec}
            elif kind == "appointment":
                body = {"appointment_id": f"APT-{actor}-{nxt()}", "patient_id": seed["a"],
                        "provider_id": seed["provider"], "starts_at": "2026-12-03T09:00:00Z"}
            elif kind == "document":
                patient = seed["b"] if actor == "B" else seed["a"]
                body = {"patient_id": patient, "provider_id": seed["provider"],
                        "document_type": "patient-message" if actor in {"A", "B"} else "clinic-message",
                        "summary": "msg", "text": "hello"}
            elif kind == "decision":
                if want == 200:
                    created = api.call("POST", "/documents",
                                       {"patient_id": seed["a"], "provider_id": seed["provider"],
                                        "document_type": "visit-summary", "requested_by": seed["provider"]},
                                       token=api.tokens["write"])[1]
                    path = f"/documents/{created['document_id']}/request-decision"
                body = {"decision": "approved", "decided_by": seed["provider"]}
            elif kind in {"read_event", "read_event_other"}:
                body = {"event_id": f"evt-{actor}-{nxt()}", "session_id": "sess", "scroll_pct": 50,
                        "dwell_seconds": 9, "client": "matrix"}
            elif kind == "review":
                body = {"summary": f"queued-{actor}-{nxt()}"}
            elif kind == "resolve":
                if want == 200:
                    created = api.call("POST", "/reviews", {"summary": f"r{nxt()}"},
                                       token=api.tokens["write"])[1]
                    path = f"/reviews/{created['review_id']}/resolve"
                body = {}
            elif kind == "enrollment":
                body = {"person_id": seed["a"]}
            elif kind == "ingest":
                body = {"patient_id": seed["a"], "provider_id": seed["provider"],
                        "document_type": "lab-summary", "external_ref": f"x-{actor}", "text": "n"}
            elif kind == "release":
                body = {}
            status, payload, _ = api.call(method, path, body, token=token)
            assert status == want, (method, template, actor, status, want, payload)
            if actor in {"A", "B"} and method == "GET" and template == "/documents" and status == 200:
                assert {d["patient_id"] for d in payload} <= {own}
            if actor in {"A", "B"} and method == "GET" and template == "/people" and status == 200:
                assert [p["person_id"] for p in payload] == [own]
            if actor in {"A", "B"} and method == "GET" and template == "/appointments" and status == 200:
                leaked = api.call("GET", f"/appointments?patient_id={other}", token=token)[1]
                assert {r["patient_id"] for r in leaked} <= {own}

    # Logout last so earlier cases still have live tokens.
    for actor in ("A", "B", "read", "write", "admin"):
        assert api.call("POST", "/auth/logout", {}, token=seed["tokens"][actor])[0] == 200
        assert api.call("GET", "/me", token=seed["tokens"][actor])[0] == 401
