# Visittray developer specification

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0. Research and non-clinical use only. Synthetic data only.
Not a medical device. No real PHI.

**Feature hold**: only fixes until the original source is evaluated. The owner requested this Rust
port; the Python implementation stays in place until full parity is accepted.

## 1. Architecture

Python: `visittray.api.Handler` (shared `core.JSONHandler`) →
`visittray.service.Visittray` (shared `core.SQLiteStore`) → SQLite.
`core.py` is byte-identical across the four active repositories.

Rust (`rust/` workspace, crate `visittray`): `axum` JSON API and clean-room UI →
the same SQLite schema through `sqlx` → optional `--features ai` read-only layer.
Default SQLite file and ports match Python (`8082` API, `8092` UI, `8765` AI chat).

## 2. Data model

| Table | Columns |
|---|---|
| `people` | `person_id`, `role` CHECK, 12 text fields NOT NULL DEFAULT '', `birth_date`, `medical_record_number` UNIQUE (nullable), timestamps |
| `specializations` | `specialization_id`, `short_name` UNIQUE, `description` |
| `provider_specializations` | (`provider_id`, `specialization_id`) |
| `appointments` | `appointment_id` TEXT PK, `patient_id`, `provider_id`, `starts_at`, `remarks`, `created_at` |
| `documents` | `document_id`, `patient_id`, `provider_id`, `created_at`, `document_type`, `summary`, `referring_provider`, `other_provider` |
| `document_text` / `review_text` | (`*_id`, `part_number`) → `content` (255-char parts, mirroring the legacy text tables) |
| `provider_requests` | `document_id` PK, `requested_by`, `decided_by`, `status`, `requested_at`, `decided_at`, `decided_actor` |
| `review_queue` | `review_id`, provider/patient descriptors, `document_date`, `summary`, `document_type`, `failure_reason`, `status` |
| `api_tokens`, `audit_log` | core |

## 3. Rules

* Patients must have role `patient`/`both`; providers, requesters and deciders `provider`/`both`.
* Only `pending` provider requests can be decided; the token actor is recorded as `decided_actor`.
* Every read and write is audited with the token actor.

## 4. Extension points (frozen during the hold)

DynaBase-style document search, role-based provider permissions, external clinical integrations
and any Sapphire-era screens are intentionally not implemented. Record the gap analysis against
the original source before adding features.

## 5. Build, test, scan

```bash
python -m pip install --require-hashes -r requirements/dev-requirements.txt
ruff check . && python -m pytest && scripts/scan.sh
```

Tests: `test_readme.py` (README examples executed), `test_service.py`, `test_api.py`,
`test_core.py`, `test_cli.py`.

Rust:

```bash
cd rust
cargo fmt --check
cargo clippy --all-targets --all-features -- -D warnings
cargo test --all-features
python parity/check.py --check
cargo audit
cargo deny check
```

Parity freezes the Python tree at `rust/parity/SOURCE_COMMIT` and compares golden service dumps.
See [PARITY_REPORT.md](PARITY_REPORT.md).

## 6. Web UI

The server-rendered web console (`webui.py` core, `web.py` pages, `web_bridge.py` in-process API bridge,
`ui` CLI sub-command) is specified in [WEB_UI.md](WEB_UI.md). UI tests: `test_web_ui.py`, `test_webui_core.py`.
