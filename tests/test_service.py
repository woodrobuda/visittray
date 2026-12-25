import pytest

from visittray.core import BadRequest, NotFound


def _people(pc):
    patient = pc.create_person({"first_name": "Avery", "last_name": "Example", "medical_record_number": "DEMO-1"},
                               "clerk")
    provider = pc.create_person({"role": "provider", "first_name": "Blake", "last_name": "Sample"}, "clerk")
    return patient["person_id"], provider["person_id"]


def test_minimal_person_and_unique_mrn(pc):
    pc.create_person({"first_name": "A", "last_name": "B"}, "c")
    pc.create_person({"first_name": "C", "last_name": "D"}, "c")  # two NULL MRNs allowed
    pc.create_person({"first_name": "E", "last_name": "F", "medical_record_number": "M1"}, "c")
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError):
        pc.create_person({"first_name": "G", "last_name": "H", "medical_record_number": "M1"}, "c")


def test_person_validation(pc):
    for bad in ({"first_name": "A"}, {"first_name": "A", "last_name": "B", "role": "x"},
                {"first_name": "A", "last_name": "B", "nickname": "n"},
                {"first_name": "A", "last_name": "B", "birth_date": "1/2/1990"}):
        with pytest.raises(BadRequest):
            pc.create_person(bad, "c")


def test_search_and_roles(pc):
    _people(pc)
    assert len(pc.search_people("c", role="provider")) == 1
    assert len(pc.search_people("c", last_name="Exa")) == 1
    with pytest.raises(BadRequest):
        pc.search_people("c", role="admin")


def test_appointments_require_roles(pc):
    pt, pr = _people(pc)
    pc.create_appointment({"appointment_id": "A-1", "patient_id": pt, "provider_id": pr,
                           "starts_at": "2026-12-01T09:00:00Z"}, "c")
    assert len(pc.list_appointments("c", patient_id=pt)) == 1
    with pytest.raises(BadRequest):
        pc.create_appointment({"appointment_id": "A-2", "patient_id": pr, "provider_id": pt,
                               "starts_at": "2026-12-01T09:00:00Z"}, "c")


def test_documents_chunked_and_requests(pc):
    pt, pr = _people(pc)
    long_text = "synthetic " * 2000
    doc = pc.create_document({"patient_id": pt, "provider_id": pr, "document_type": "note", "text": long_text,
                              "requested_by": pr}, "c")
    assert pc.get_document(doc["document_id"], "c")["text"] == long_text.strip()
    with pytest.raises(BadRequest):
        pc.decide_request(doc["document_id"], "approved", pt, "c")  # decider must be a provider
    decided = pc.decide_request(doc["document_id"], "approved", pr, "c")
    assert decided["status"] == "approved" and decided["decided_actor"] == "c"
    with pytest.raises(NotFound):
        pc.decide_request(doc["document_id"], "rejected", pr, "c")  # already decided
    with pytest.raises(BadRequest):
        pc.create_document({"patient_id": pt, "provider_id": pr, "document_type": "n", "requested_by": pt}, "c")
    assert len(pc.list_documents("c", patient_id=pt)) == 1


def test_reviews(pc):
    review = pc.add_review({"patient_name": "Synthetic Person", "summary": "unlinked", "text": "x" * 600}, "c")
    assert len(pc.list_reviews("c")) == 1
    pc.resolve_review(review["review_id"], "c")
    assert pc.list_reviews("c") == [] and len(pc.list_reviews("c", "resolved")) == 1
    with pytest.raises(NotFound):
        pc.resolve_review(999, "c")
    with pytest.raises(BadRequest):
        pc.add_review({"bogus": 1}, "c")


def test_reads_audited(pc):
    pt, _ = _people(pc)
    pc.person(pt, "viewer")
    assert any(e["actor"] == "viewer" and e["action"] == "read_person" for e in pc.audit_events("person", pt))
