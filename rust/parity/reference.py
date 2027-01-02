# Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
"""Frozen Python reference dump for the Rust parity harness."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import visittray.core as core  # noqa: E402
import visittray.service as service  # noqa: E402
from visittray.service import Visittray  # noqa: E402

FIXED_NOW = "2026-12-01T12:00:00+00:00"
TIME_KEYS = {"created_at", "updated_at", "requested_at", "decided_at"}


def _freeze() -> None:
    core.utc_now = lambda: FIXED_NOW
    service.utc_now = lambda: FIXED_NOW


def _strip(value):
    if isinstance(value, dict):
        return {k: ("<ts>" if k in TIME_KEYS else _strip(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def dump() -> dict:
    _freeze()
    with tempfile.TemporaryDirectory() as tmp:
        pc = Visittray(Path(tmp) / "parity.sqlite3")
        patient = pc.create_person(
            {"role": "patient", "first_name": "Sample", "last_name": "Patient", "medical_record_number": "MRN-001"},
            "parity",
        )
        provider = pc.create_person({"role": "provider", "first_name": "Sample", "last_name": "Provider"}, "parity")
        spec = pc.add_specialization("CARD", "Cardiology", "parity")
        pc.assign_specialization(provider["person_id"], spec["specialization_id"], "parity")
        appt = pc.create_appointment(
            {
                "appointment_id": "APT-1",
                "patient_id": patient["person_id"],
                "provider_id": provider["person_id"],
                "starts_at": "2026-12-01T09:00:00Z",
                "remarks": "synthetic",
            },
            "parity",
        )
        long_text = "synthetic " * 40
        doc = pc.create_document(
            {
                "patient_id": patient["person_id"],
                "provider_id": provider["person_id"],
                "document_type": "visit-summary",
                "summary": "Follow-up visit",
                "text": long_text,
                "requested_by": provider["person_id"],
            },
            "parity",
        )
        decided = pc.decide_request(doc["document_id"], "approved", provider["person_id"], "parity")
        review = pc.add_review(
            {"patient_name": "Synthetic Person", "summary": "unlinked", "failure_reason": "MRN not found",
             "text": "x" * 300},
            "parity",
        )
        resolved = pc.resolve_review(review["review_id"], "parity")
        pc.create_token("parity-staff", "read")
        enrollment = pc.create_enrollment(patient["person_id"], "parity")
        session = pc.enroll(enrollment["code"], "parity-phone")
        pc.record_read_event(
            doc["document_id"],
            patient["person_id"],
            {"event_id": "parity-evt-1", "session_id": "parity", "scroll_pct": 50,
             "dwell_seconds": 8, "client": "parity"},
            f"patient-{patient['person_id']}",
        )
        engagement = pc.engagement(patient["person_id"], "parity")
        errors = {}
        try:
            pc.create_person({"first_name": "A"}, "parity")
        except Exception as exc:  # noqa: BLE001 - capture the reference error text
            errors["missing_last_name"] = str(exc)
        try:
            pc.search_people("parity", role="admin")
        except Exception as exc:  # noqa: BLE001
            errors["bad_role_filter"] = str(exc)
        try:
            pc.person(999, "parity")
        except Exception as exc:  # noqa: BLE001
            errors["unknown_person"] = str(exc)
        try:
            pc.decide_request(doc["document_id"], "rejected", provider["person_id"], "parity")
        except Exception as exc:  # noqa: BLE001
            errors["already_decided"] = str(exc)
        return _strip({
            "patient": patient,
            "provider": provider,
            "specialization": spec,
            "appointment": appt,
            "document": doc,
            "decision": decided,
            "review": review,
            "resolved": resolved,
            "search_patients": pc.search_people("parity", role="patient"),
            "appointments": pc.list_appointments("parity"),
            "documents": pc.list_documents("parity"),
            "reviews_resolved": pc.list_reviews("parity", "resolved"),
            "errors": errors,
            "enrollment_person": enrollment["person_id"],
            "enroll_person": session["person_id"],
            "engagement": {
                "patient_id": engagement["patient_id"],
                "read_count": engagement["documents"][0]["read_count"] if engagement["documents"] else 0,
                "notice": engagement["notice"],
            },
            "tokens": [
                {k: row[k] for k in ("actor", "role", "principal_type", "legacy") if k in row}
                for row in pc.list_tokens()
            ],
        })


def main() -> int:
    payload = dump()
    text = json.dumps(payload, indent=2, sort_keys=True)
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
