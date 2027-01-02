# Visittray

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0 (see [LICENSE](LICENSE)).
**Non-clinical / research use only — not a medical device. Synthetic data only; do not use with real PHI or patient data.**

A Python/SQLite API for selected patient-communication workflows: a patient/provider directory,
provider specializations, appointments, documents with long text, provider-request approvals,
and a review queue for documents that could not be linked to a patient. Includes both a Python reference implementation and a verified Rust port (`rust/`).

The port's README example for creating a person failed (`NOT NULL constraint failed`, HTTP 409)
because omitted optional fields were written as NULL. That defect (E-7) is fixed, and the
examples below are executed by the test suite (`tests/test_readme.py`).

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate
python -m pip install --require-hashes -r requirements/dev-requirements.txt
export PYTHONPATH=src
python -m visittray create-token --actor clerk1 --role write   # printed once; expires
python -m visittray serve                                      # http://127.0.0.1:8082
python -m visittray create-enrollment --person-id 1            # patient sign-in code
```

Example person:

```json
{
  "role": "patient",
  "first_name": "Sample",
  "last_name": "Patient",
  "medical_record_number": "MRN-001"
}
```

Example provider:

```json
{
  "role": "provider",
  "first_name": "Sample",
  "last_name": "Provider"
}
```

Example document:

```json
{
  "patient_id": 1,
  "provider_id": 2,
  "document_type": "visit-summary",
  "summary": "Follow-up visit",
  "text": "Synthetic example text"
}
```

```bash
curl -s -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"role":"patient","first_name":"Sample","last_name":"Patient","medical_record_number":"MRN-001"}' \
  http://127.0.0.1:8082/people
```

Web UI: `python -m visittray ui` (loopback by default) · [Web UI spec](docs/WEB_UI.md) · user manual also as
[DOCX](docs/USER_MANUAL.docx).

Docs: [User manual](docs/USER_MANUAL.md) · [Developer spec](docs/DEVELOPER_SPEC.md) ·
[Requirements](docs/REQUIREMENTS.md) · [Security analysis](docs/SECURITY_ANALYSIS.md) ·
[Provenance](docs/PROVENANCE.md) · [Changelog](CHANGELOG.md)

Development gate: `ruff check . && python -m pytest && scripts/scan.sh`.

## Rust port

A Rust implementation lives in [`rust/`](rust/). It keeps the Python library unchanged and uses the
same SQLite schema, tokens and ports. Research and non-clinical use only; synthetic data only;
not a medical device; no real PHI.

```bash
cd rust && cargo build --release
./target/release/visittray --database visittray.sqlite3 serve
python parity/check.py --check
```

Parity report: [docs/PARITY_REPORT.md](docs/PARITY_REPORT.md). Security scans: [docs/SECURITY_SCAN.md](docs/SECURITY_SCAN.md).

## Mobile patient app

A Flutter iOS/Android patient app lives in [`mobile/`](mobile/). It maps visits, messages, and
check-in onto the live JSON API, stores tokens in the device Keychain/Keystore, encrypts the
offline cache with SQLCipher, and keeps AI assistance off unless the operator enables it.
Research and non-clinical use only; synthetic data only.

```bash
cd mobile && flutter pub get && flutter test
```

See [mobile/ARCHITECTURE.md](mobile/ARCHITECTURE.md), [mobile/THREAT_MODEL.md](mobile/THREAT_MODEL.md),
[mobile/DEPLOYMENT_GUIDE.md](mobile/DEPLOYMENT_GUIDE.md),
[mobile/docs/MOBILE_USER_MANUAL.md](mobile/docs/MOBILE_USER_MANUAL.md),
and [mobile/docs/MOBILE_USER_MANUAL.docx](mobile/docs/MOBILE_USER_MANUAL.docx).

## AI access (read-only, advisory)

An MCP server and a web chat can answer questions about this data without changing it:
`python -m visittray.ai mcp` (stdio) or `python -m visittray.ai web` (http://127.0.0.1:8765). The model
backend is any OpenAI-compatible endpoint, local models included, and is off by default. See
[docs/AI_ACCESS.md](docs/AI_ACCESS.md) for setup, the tool list and the security model.

**AI kill switch.** AI access is off unless `REPO_AI_ENABLED=1` is set, and `REPO_AI_DISABLED=1` always forces it off, even when a model, URL or API key is configured. When it is off, the AI command exits (code 3) before touching the database or any model, no MCP tools or chat routes exist, and the application runs normally without the AI dependencies. To remove AI entirely, see [Remove AI access entirely](docs/AI_ACCESS.md#remove-ai-access-entirely).
