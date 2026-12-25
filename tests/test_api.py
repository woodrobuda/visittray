def test_auth_roles_actor(api, pc):
    t = api.tokens
    assert api.call("GET", "/health")[0] == 200
    assert api.call("GET", "/people")[0] == 401
    assert api.call("POST", "/people", {"first_name": "A", "last_name": "B"}, token=t["read"])[0] == 403
    status, person, _ = api.call("POST", "/people", {"first_name": "A", "last_name": "B"}, token=t["write"],
                                 headers={"X-Actor": "spoof"})
    assert status == 201
    assert {e["actor"] for e in pc.audit_events("person", person["person_id"])} == {"write-user"}
    assert api.call("GET", f"/people/{person['person_id']}", token=t["read"])[0] == 200
    assert api.call("GET", "/audit", token=t["write"])[0] == 403


def test_full_flow(api):
    w = api.tokens["write"]
    pt = api.call("POST", "/people", {"first_name": "Avery", "last_name": "Example"}, token=w)[1]["person_id"]
    pr = api.call("POST", "/people", {"role": "provider", "first_name": "B", "last_name": "S"}, token=w)[1]["person_id"]
    spec = api.call("POST", "/specializations", {"short_name": "CARD"}, token=w)[1]
    assert api.call("POST", f"/providers/{pr}/specializations", {"specialization_id": spec["specialization_id"]},
                    token=w)[0] == 200
    assert api.call("POST", "/appointments", {"appointment_id": "X1", "patient_id": pt, "provider_id": pr,
                                              "starts_at": "2026-12-01T09:00:00Z"}, token=w)[0] == 201
    doc = api.call("POST", "/documents", {"patient_id": pt, "provider_id": pr, "document_type": "summary",
                                          "requested_by": pr}, token=w)[1]
    assert api.call("POST", f"/documents/{doc['document_id']}/request-decision",
                    {"decision": "approved", "decided_by": pr}, token=w)[0] == 200
    assert len(api.call("GET", f"/documents?patient_id={pt}", token=w)[1]) == 1
    review = api.call("POST", "/reviews", {"summary": "unlinked"}, token=w)[1]
    assert api.call("POST", f"/reviews/{review['review_id']}/resolve", token=w)[0] == 200
    assert api.call("GET", "/reviews?status=resolved", token=w)[0] == 200


def test_errors(api):
    w = api.tokens["write"]
    assert api.call("GET", "/people/999", token=w)[0] == 404
    assert api.call("GET", "/people?limit=x", token=w)[0] == 400
    assert api.call("GET", "/appointments?patient_id=abc", token=w)[0] == 400
    assert api.call("POST", "/people", raw=b"{", token=w)[0] == 400
    assert api.call("POST", "/appointments", {"appointment_id": "Z"}, token=w)[0] == 400
