# Copyright 2026 Roy Woods
"""visittray adapter for the read-only AI layer.

Added under an owner-approved exception to the repository's feature hold (2026-11-14): the hold is
lifted for this read-only AI access layer only. Outputs are masked: people appear as internal ids,
initials and role; addresses, phones, birth dates, MRNs, document text, summaries and review-queue
patient names/MRNs are never returned. Creating people, appointments, documents, provider-request
decisions and review resolutions stay with humans via the visittray API.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from .killswitch import require_enabled
from .redaction import mask_name
from .runtime import AdapterSpec, Runtime, build_runtime
from .sqlite_source import ReadOnlySQLite, app_token_resolver
from .tools import Tool

ID_SCHEMA = {"type": "integer", "minimum": 1, "maximum": 2_147_483_647}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 100, "default": 25}
DATE = {"type": "string", "maxLength": 10, "default": ""}
SYSTEM_PROMPT = """\
Application: visittray, a patient/provider directory with specializations, appointments, documents, \
provider-request approvals and a review queue for documents that could not be linked to a patient. People are \
shown by internal id and initials only; document and review text is never available to you. You cannot create or \
change people, appointments or documents, decide provider requests or resolve reviews; use propose_change.
"""
HOW_TO_APPLY = (
    "A user with the 'write' API role applies it through the visittray API (e.g. POST "
    "/documents/{id}/request-decision or /reviews/{id}/resolve). Nothing was changed by the AI."
)


def _person(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "person_id": row["person_id"],
        "role": row["role"],
        "initials": f"{mask_name(row.get('first_name'))}{mask_name(row.get('last_name'))}",
    }


class CommunicatorTools:
    def __init__(self, source: ReadOnlySQLite) -> None:
        self.db = source

    def _counts(self, sql: str) -> dict[str, int]:
        return {str(r["k"]): r["n"] for r in self.db.rows(sql)}

    def communicator_summary(self, _args: dict[str, Any]) -> dict[str, Any]:
        return {
            "people_by_role": self._counts("SELECT role AS k, COUNT(*) AS n FROM people GROUP BY role"),
            "appointments": self.db.scalar("SELECT COUNT(*) FROM appointments"),
            "documents_by_type": self._counts(
                "SELECT document_type AS k, COUNT(*) AS n FROM documents GROUP BY document_type"
            ),
            "provider_requests_by_status": self._counts(
                "SELECT status AS k, COUNT(*) AS n FROM provider_requests GROUP BY status"
            ),
            "review_queue_by_status": self._counts(
                "SELECT status AS k, COUNT(*) AS n FROM review_queue GROUP BY status"
            ),
        }

    def list_specializations(self, _args: dict[str, Any]) -> list[dict[str, Any]]:
        return self.db.rows(
            "SELECT s.specialization_id, s.short_name, s.description, COUNT(ps.provider_id) AS providers "
            "FROM specializations s LEFT JOIN provider_specializations ps ON ps.specialization_id=s.specialization_id "
            "GROUP BY s.specialization_id ORDER BY s.short_name LIMIT 200"
        )

    def provider_directory(self, args: dict[str, Any]) -> list[dict[str, Any]]:
        rows = self.db.rows(
            "SELECT p.person_id, p.role, p.first_name, p.last_name, "
            "(SELECT group_concat(s.short_name, ',') FROM provider_specializations ps JOIN specializations s "
            " ON s.specialization_id=ps.specialization_id WHERE ps.provider_id=p.person_id) AS specializations "
            "FROM people p WHERE p.role IN ('provider','both') AND (?='' OR EXISTS(SELECT 1 FROM "
            "provider_specializations ps JOIN specializations s ON s.specialization_id=ps.specialization_id "
            "WHERE ps.provider_id=p.person_id AND s.short_name=?)) ORDER BY p.person_id LIMIT ?",
            (args["specialization"], args["specialization"], args["limit"]),
        )
        return [
            {**_person(r), "specializations": (r["specializations"] or "").split(",") if r["specializations"] else []}
            for r in rows
        ]

    def appointment_load(self, args: dict[str, Any]) -> list[dict[str, Any]]:
        return self.db.rows(
            "SELECT provider_id, substr(starts_at,1,10) AS day, COUNT(*) AS appointments FROM appointments "
            "WHERE (?='' OR substr(starts_at,1,10)>=?) AND (?='' OR substr(starts_at,1,10)<=?) "
            "GROUP BY provider_id, day ORDER BY day, provider_id LIMIT 500",
            (args["from_date"], args["from_date"], args["to_date"], args["to_date"]),
        )

    def pending_provider_requests(self, args: dict[str, Any]) -> list[dict[str, Any]]:
        return self.db.rows(
            "SELECT r.document_id, d.document_type, d.patient_id, d.provider_id, r.requested_by, r.requested_at, "
            "CAST(julianday('now') - julianday(r.requested_at) AS INTEGER) AS age_days FROM provider_requests r "
            "JOIN documents d ON d.document_id=r.document_id WHERE r.status='pending' ORDER BY r.requested_at LIMIT ?",
            (args["limit"],),
        )

    def review_queue(self, args: dict[str, Any]) -> list[dict[str, Any]]:
        return self.db.rows(
            "SELECT review_id, document_type, document_date, substr(failure_reason,1,200) AS failure_reason, status, "
            "(patient_mrn <> '') AS has_mrn, (patient_name <> '') AS has_patient_name, "
            "(SELECT COALESCE(SUM(length(content)),0) FROM review_text t WHERE t.review_id=q.review_id) AS text_chars "
            "FROM review_queue q WHERE status=? ORDER BY review_id LIMIT ?",
            (args["status"], args["limit"]),
        )

    def document_overview(self, args: dict[str, Any]) -> dict[str, Any]:
        doc = self.db.one(
            "SELECT document_id, patient_id, provider_id, created_at, document_type, "
            "(referring_provider <> '') AS has_referring_provider, (summary <> '') AS has_summary FROM documents "
            "WHERE document_id=?",
            (args["document_id"],),
            missing="unknown document",
        )
        doc["text_chars"] = self.db.scalar(
            "SELECT COALESCE(SUM(length(content)),0) FROM document_text WHERE document_id=?", (doc["document_id"],)
        )
        request = self.db.rows(
            "SELECT status, requested_at, decided_at FROM provider_requests WHERE document_id=?", (doc["document_id"],)
        )
        doc["provider_request"] = request[0] if request else None
        return doc

    def tools(self) -> list[Tool]:
        obj = "object"
        return [
            Tool(
                "communicator_summary",
                "Counts of people by role, appointments, documents by type, provider "
                "requests and review queue by status.",
                self.communicator_summary,
            ),
            Tool("list_specializations", "Provider specializations with provider counts.", self.list_specializations),
            Tool(
                "provider_directory",
                "Providers (id, initials, specializations), optionally by specialization.",
                self.provider_directory,
                {
                    "type": obj,
                    "properties": {
                        "specialization": {"type": "string", "maxLength": 64, "default": ""},
                        "limit": LIMIT,
                    },
                    "additionalProperties": False,
                },
            ),
            Tool(
                "appointment_load",
                "Appointments per provider per day (aggregate).",
                self.appointment_load,
                {"type": obj, "properties": {"from_date": DATE, "to_date": DATE}, "additionalProperties": False},
            ),
            Tool(
                "pending_provider_requests",
                "Provider requests awaiting a decision, oldest first (ids, type, age).",
                self.pending_provider_requests,
                {"type": obj, "properties": {"limit": LIMIT}, "additionalProperties": False},
                min_role="analyst",
            ),
            Tool(
                "review_queue",
                "Unlinked documents in the review queue: type, date, failure reason, whether an "
                "MRN/name was supplied (values not shown).",
                self.review_queue,
                {
                    "type": obj,
                    "properties": {
                        "status": {"type": "string", "enum": ["open", "resolved"], "default": "open"},
                        "limit": LIMIT,
                    },
                    "additionalProperties": False,
                },
                min_role="analyst",
            ),
            Tool(
                "document_overview",
                "Metadata for one document and its provider request (no text).",
                self.document_overview,
                {
                    "type": obj,
                    "properties": {"document_id": ID_SCHEMA},
                    "required": ["document_id"],
                    "additionalProperties": False,
                },
                min_role="analyst",
            ),
        ]


def build(env: Mapping[str, str] | None = None) -> Runtime:
    source_env = dict(os.environ if env is None else env)
    require_enabled(source_env)  # kill switch: nothing (database, auth, model) is touched while AI is off
    source = ReadOnlySQLite(source_env.get("VISITTRAY_DATABASE", "visittray.sqlite3"))
    spec = AdapterSpec(
        app_name="visittray",
        tools=CommunicatorTools(source).tools(),
        system_prompt=SYSTEM_PROMPT,
        how_to_apply=HOW_TO_APPLY,
        extra_sensitive_keys=(
            "medical_record_number",
            "patient_mrn",
            "patient_name",
            "phone",
            "street",
            "postal_code",
            "birth_date",
            "maiden_name",
            "text",
            "summary",
            "remarks",
        ),
        principal_resolver=app_token_resolver(source),
    )
    return build_runtime(spec, source_env)
