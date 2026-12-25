# Copyright 2026 Roy Woods
"""Visittray web UI: pages, flows, role checks and negative tests (synthetic data only)."""
from __future__ import annotations

import importlib
import sys

import pytest

from uiclient import UIClient, start
from visittray.service import Visittray
from visittray.web import create_ui
from visittray.webui import build_ui_server


@pytest.fixture()
def env(tmp_path):
    pc = Visittray(tmp_path / "pc.sqlite3")
    tokens = {r: pc.create_token(f"{r}-staff", r) for r in ("read", "write", "admin")}
    patient = pc.create_person({"role": "patient", "first_name": "Rhea", "last_name": "Solano",
                                "medical_record_number": "SYN-100", "birth_date": "1980-02-03"}, "seed")
    provider = pc.create_person({"role": "provider", "first_name": "Ivo", "last_name": "Marsh"}, "seed")
    other = pc.create_person({"role": "provider", "first_name": "Uma", "last_name": "Kerr"}, "seed")
    pc.create_appointment({"appointment_id": "APT-1", "patient_id": patient["person_id"],
                           "provider_id": provider["person_id"], "starts_at": "2026-11-20T09:30:00"}, "seed")
    doc = pc.create_document({"patient_id": patient["person_id"], "provider_id": provider["person_id"],
                              "document_type": "Referral", "summary": "<script>alert(1)</script>",
                              "text": "Synthetic referral letter.", "requested_by": other["person_id"]}, "seed")
    review = pc.add_review({"failure_reason": "MRN not found", "patient_name": "R Solano", "document_type": "Lab",
                            "text": "Synthetic lab result"}, "seed")
    server = start(build_ui_server(create_ui(pc), "127.0.0.1", 0))
    yield {"c": UIClient(server), "t": tokens, "pc": pc, "patient": patient["person_id"],
           "provider": provider["person_id"], "other": other["person_id"], "doc": doc["document_id"],
           "review": review["review_id"]}
    server.shutdown()
    server.server_close()


def test_overview(env):
    c = env["c"]
    c.login(env["t"]["read"])
    status, text, _ = c.get("/")
    assert status == 200 and "Open review items" in text and "Pending provider requests" in text


def test_directory_search_and_person_detail(env):
    c = env["c"]
    c.login(env["t"]["read"])
    _, text, _ = c.get("/people?role=patient&last_name=Sol")
    assert "Rhea Solano" in text and "Ivo Marsh" not in text
    assert c.get("/people?role=admin")[0] == 400
    status, text, _ = c.get(f"/people/{env['patient']}")
    assert status == 200 and "APT-1" in text and "Referral" in text


def test_document_view_escapes_and_shows_text(env):
    c = env["c"]
    c.login(env["t"]["read"])
    status, text, _ = c.get(f"/documents/{env['doc']}")
    assert status == 200 and "Synthetic referral letter." in text
    assert "<script>alert(1)</script>" not in text and "&lt;script&gt;" in text
    assert "/decision" not in text  # read role sees no decision form
    _, text, _ = c.get("/documents?pending=1")
    assert f"/documents/{env['doc']}" in text


def test_provider_request_decision_requires_confirmation(env):
    c = env["c"]
    c.login(env["t"]["write"])
    page = f"/documents/{env['doc']}"
    form = {"decision": "approved", "decided_by": str(env["provider"])}
    assert c.post(f"{page}/decision", form, csrf_from=page)[0] == 400
    assert env["pc"].get_document(env["doc"], "t")["request"]["status"] == "pending"
    assert c.post(f"{page}/decision", {**form, "confirm": "yes"}, csrf_from=page)[0] == 303
    req = env["pc"].get_document(env["doc"], "t")["request"]
    assert req["status"] == "approved" and req["decided_actor"] == "write-staff"
    assert c.post(f"{page}/decision", {**form, "confirm": "yes"}, csrf_from="/documents")[0] == 404  # not pending
    assert "Decided approved" in c.get(page)[1]


def test_decision_by_non_provider_rejected(env):
    c = env["c"]
    c.login(env["t"]["write"])
    page = f"/documents/{env['doc']}"
    status, _, _ = c.post(f"{page}/decision", {"decision": "approved", "decided_by": str(env["patient"]),
                                              "confirm": "yes"}, csrf_from=page)
    assert status == 400


def test_review_queue_resolve_flow(env):
    c = env["c"]
    c.login(env["t"]["write"])
    _, text, _ = c.get("/reviews")
    assert "MRN not found" in text
    page = f"/reviews/{env['review']}"
    assert "Synthetic lab result" in c.get(page)[1]
    assert c.post(f"{page}/resolve", {}, csrf_from=page)[0] == 400
    assert c.post(f"{page}/resolve", {"confirm": "yes"}, csrf_from=page)[0] == 303
    assert env["pc"].get_review(env["review"], "t")["status"] == "resolved"
    assert f"#{env['review']}" in c.get("/reviews?status=resolved")[1]


def test_create_person_appointment_document_review(env):
    c = env["c"]
    c.login(env["t"]["write"])
    status, _, headers = c.post("/people/new", {"role": "patient", "first_name": "Tal", "last_name": "Ibe"},
                                csrf_from="/people/new")
    assert status == 303
    new_id = int(headers["Location"].rsplit("/", 1)[1])
    assert c.post("/appointments/new", {"appointment_id": "APT-2", "patient_id": str(new_id),
                                        "provider_id": str(env["provider"]), "starts_at": "2026-12-01T10:00"},
                  csrf_from="/appointments/new")[0] == 303
    assert c.post("/documents/new", {"patient_id": str(new_id), "provider_id": str(env["provider"]),
                                     "document_type": "Letter", "text": "hello"}, csrf_from="/documents/new")[0] == 303
    assert c.post("/reviews/new", {"failure_reason": "Unreadable", "text": "x"}, csrf_from="/reviews/new")[0] == 303
    assert c.post("/appointments/new", {"appointment_id": "APT-3", "patient_id": str(env["provider"]),
                                        "provider_id": str(env["provider"]), "starts_at": "2026-12-01T10:00"},
                  csrf_from="/appointments/new")[0] == 400  # provider is not a patient
    assert c.post("/people/new", {"role": "patient", "first_name": "Dup", "last_name": "Mrn",
                                  "medical_record_number": "SYN-100"}, csrf_from="/people/new")[0] == 409


def test_read_role_cannot_change_anything(env):
    c = env["c"]
    c.login(env["t"]["read"])
    for path in ("/people/new", "/appointments/new", "/documents/new", "/reviews/new"):
        assert c.get(path)[0] == 403
        assert c.post(path, {"first_name": "x"}, csrf_from="/")[0] == 403
    assert c.post(f"/documents/{env['doc']}/decision", {"decision": "approved", "decided_by": str(env["provider"]),
                                                        "confirm": "yes"}, csrf_from="/")[0] == 403
    assert c.post(f"/reviews/{env['review']}/resolve", {"confirm": "yes"}, csrf_from="/")[0] == 403
    assert env["pc"].get_review(env["review"], "t")["status"] == "open"
    assert c.get("/audit")[0] == 403


def test_unknown_objects_404(env):
    c = env["c"]
    c.login(env["t"]["write"])
    for path in ("/people/999999", "/documents/999999", "/reviews/999999"):
        assert c.get(path)[0] == 404
    assert c.post("/reviews/999999/resolve", {"confirm": "yes"}, csrf_from="/")[0] == 404
    assert c.get("/appointments?patient_id=abc")[0] == 400


def test_admin_audit(env):
    c = env["c"]
    c.login(env["t"]["admin"])
    status, text, _ = c.get("/audit")
    assert status == 200 and "create_document" in text and "Solano" not in text


def test_ui_works_with_ai_disabled(env, monkeypatch):
    monkeypatch.setenv("REPO_AI_DISABLED", "1")
    for name in [m for m in sys.modules if m.startswith("visittray.ai")]:
        monkeypatch.delitem(sys.modules, name)
    importlib.reload(importlib.import_module("visittray.web"))
    env["c"].login(env["t"]["read"])
    assert env["c"].get("/reviews")[0] == 200
    assert not any(m.startswith("visittray.ai") for m in sys.modules)


def test_cli_ui_defaults():
    from visittray.cli import build_parser
    args = build_parser().parse_args(["ui"])
    assert args.host == "127.0.0.1" and args.port == 8092
