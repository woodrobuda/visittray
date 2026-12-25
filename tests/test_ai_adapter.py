# Copyright 2026 Roy Woods
"""visittray AI adapter: read-only enforcement and masking. Synthetic data only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from visittray.ai.__main__ import main as ai_main
from visittray.ai.adapter import build
from visittray.ai.killswitch import EXIT_DISABLED, AIDisabledError
from visittray.ai.tools import Principal, ToolError
from visittray.ai.web import create_app
from visittray.service import Visittray

ANALYST = Principal("analyst-1", "analyst", "test")
VIEWER = Principal("viewer-1", "viewer", "test")


@pytest.fixture(autouse=True)
def _ai_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the enabled layer; the disabled default is tested below and in test_ai_kill_switch.py."""
    monkeypatch.setenv("REPO_AI_ENABLED", "1")
    monkeypatch.delenv("REPO_AI_DISABLED", raising=False)


@pytest.fixture
def seeded(tmp_path: Path) -> dict[str, Any]:
    path = tmp_path / "pc.sqlite3"
    pc = Visittray(path)
    patient = pc.create_person(
        {
            "role": "patient",
            "first_name": "Quinn",
            "last_name": "Sample",
            "medical_record_number": "MRN-4242",
            "phone": "555-0100",
            "street": "1 Test Way",
        },
        "seed",
    )
    provider = pc.create_person({"role": "provider", "first_name": "Dana", "last_name": "Provider"}, "seed")
    spec = pc.add_specialization("CARD", "Cardiology", "seed")
    pc.assign_specialization(provider["person_id"], spec["specialization_id"], "seed")
    pc.create_appointment(
        {
            "appointment_id": "A-1",
            "starts_at": "2026-11-20T09:00:00",
            "patient_id": patient["person_id"],
            "provider_id": provider["person_id"],
            "remarks": "bring list of meds",
        },
        "seed",
    )
    doc = pc.create_document(
        {
            "patient_id": patient["person_id"],
            "provider_id": provider["person_id"],
            "document_type": "visit-summary",
            "summary": "Follow-up for chest pain",
            "text": "Synthetic confidential narrative",
            "requested_by": provider["person_id"],
        },
        "seed",
    )
    pc.add_review(
        {
            "patient_name": "Robin Unlinked",
            "patient_mrn": "MRN-9999",
            "document_type": "lab",
            "failure_reason": "MRN not found",
            "summary": "potassium high",
            "text": "lab narrative",
        },
        "seed",
    )
    env = {
        "REPO_AI_ENABLED": "1",
        "VISITTRAY_DATABASE": str(path),
        "REPO_AI_AUDIT_LOG": str(tmp_path / "ai-audit.jsonl"),
    }
    return {"path": path, "doc": doc["document_id"], "env": env, "token": pc.create_token("clerk1", "read")}


def test_tools_are_read_only_and_masked(seeded: dict[str, Any]) -> None:
    before = hashlib.sha256(seeded["path"].read_bytes()).hexdigest()
    reg = build(seeded["env"]).registry
    summary = reg.call(VIEWER, "communicator_summary", {})
    assert summary["people_by_role"] == {"patient": 1, "provider": 1}
    assert summary["provider_requests_by_status"] == {"pending": 1} and summary["review_queue_by_status"] == {"open": 1}
    assert reg.call(VIEWER, "list_specializations", {})[0]["providers"] == 1
    directory = reg.call(VIEWER, "provider_directory", {"specialization": "CARD"})
    assert directory[0]["initials"] == "D.P." and directory[0]["specializations"] == ["CARD"]
    assert reg.call(VIEWER, "appointment_load", {"from_date": "2026-11-01"})[0]["appointments"] == 1
    pending = reg.call(ANALYST, "pending_provider_requests", {})
    assert pending[0]["document_id"] == seeded["doc"]
    queue = reg.call(ANALYST, "review_queue", {})
    assert queue[0]["failure_reason"] == "MRN not found" and queue[0]["has_mrn"] == 1
    overview = reg.call(ANALYST, "document_overview", {"document_id": seeded["doc"]})
    assert overview["text_chars"] == len("Synthetic confidential narrative") and overview["has_summary"] == 1
    assert overview["provider_request"]["status"] == "pending"
    text = json.dumps([summary, directory, pending, queue, overview])
    for secret in (
        "Quinn",
        "Dana",
        "MRN-4242",
        "MRN-9999",
        "Robin",
        "555-0100",
        "chest pain",
        "confidential",
        "potassium",
        "meds",
    ):
        assert secret not in text
    assert hashlib.sha256(seeded["path"].read_bytes()).hexdigest() == before


def test_roles_validation_and_entry_point(
    seeded: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    reg = build(seeded["env"]).registry
    with pytest.raises(ToolError, match="analyst"):
        reg.call(VIEWER, "review_queue", {})
    with pytest.raises(ToolError, match="unknown document"):
        reg.call(ANALYST, "document_overview", {"document_id": 404})
    with pytest.raises(ToolError):
        reg.call(ANALYST, "review_queue", {"status": "deleted"})
    client = TestClient(create_app(build(seeded["env"])), base_url="http://127.0.0.1")
    me = client.get("/api/tools", headers={"Authorization": f"Bearer {seeded['token']}"}).json()
    assert me["principal"] == "app:clerk1" and me["role"] == "viewer"
    for key, value in seeded["env"].items():
        monkeypatch.setenv(key, value)
    assert ai_main(["tools"]) == 0
    assert "document_overview" in capsys.readouterr().out


@pytest.mark.parametrize(
    "env",
    [
        {},
        {
            "REPO_AI_ENABLED": "1",
            "REPO_AI_DISABLED": "1",
            "REPO_AI_BASE_URL": "http://127.0.0.1:9/v1",
            "REPO_AI_MODEL": "m",
        },
    ],
)
def test_kill_switch_stops_adapter_before_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], env: dict[str, str]
) -> None:
    missing = tmp_path / "never-opened.sqlite3"
    with pytest.raises(AIDisabledError):
        build({**env, "VISITTRAY_DATABASE": str(missing)})
    monkeypatch.delenv("REPO_AI_ENABLED")
    monkeypatch.setenv("VISITTRAY_DATABASE", str(missing))
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    for argv in (["mcp"], ["web"], ["tools"]):
        assert ai_main(argv) == EXIT_DISABLED
    assert "AI access is disabled" in capsys.readouterr().err
    assert not missing.exists()
