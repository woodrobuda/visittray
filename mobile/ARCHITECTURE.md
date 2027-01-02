# Visittray mobile architecture

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
**Non-clinical / research use only — not a medical device. Synthetic data only; do not use with real PHI or patient data.**

## Stack choice

The patient app is **Flutter** (Dart), targeting iOS and Android from `mobile/`.

| Need | Why Flutter |
|---|---|
| Strong typing | Dart null safety and explicit models for the live JSON contract |
| Device secrets | `flutter_secure_storage` maps to iOS Keychain and Android Keystore |
| Encrypted offline store | `sqflite_sqlcipher` keeps the cache and outbox encrypted at rest |
| UI polish and accessibility | Material widgets, Dynamic Type, TalkBack/VoiceOver semantics |
| Linux CI | `flutter analyze`, `flutter test`, and Android builds run on Ubuntu |
| Native controls | FLAG_SECURE, ATS, backup exclusion, and privacy overlays stay in platform projects |

The Python service and Rust port remain the systems of record. The mobile app does not change those APIs.

## Module layout

```
mobile/
  lib/config/          build/runtime endpoints, pins, AI opt-in
  lib/security/        TLS policy, vault, lock, validation, redacting logger
  lib/api/             visittray JSON client + optional AI client
  lib/data/            SQLCipher store, outbox, checksums, sync engine
  lib/state/           AppController
  lib/ui/              visits, messages, tasks, settings, lock
  android/ ios/        platform security configuration
  test/                unit and widget tests
```

## Live API contract mapping

Inspected from `src/visittray/api.py`, `src/visittray/core.py`, `src/visittray/service.py`, and `rust/crates/visittray/src/api.rs`. Python and Rust share the same routes, roles, and error codes.

### Transport and auth

| Item | Live behaviour | Mobile mapping |
|---|---|---|
| Base URL | Python/Rust API default `127.0.0.1:8082` | Configurable HTTPS URL; HTTP only for loopback debug |
| Health | `GET /health` unauthenticated → `{"status":"ok"}` | Used before sign-in |
| Auth | Enrollment code → access + refresh tokens; hashes stored server-side | Tokens kept in Keychain/Keystore; refresh on 401 |
| Roles | `read` < `write` < `admin`; patient tokens bound to one subject | Patient sees only own records; server ignores a differing patient id |
| Actor | Taken from the token, never from a client header | App never sends `X-Actor` |
| Errors | 400 invalid, 401 token, 403 role, 404 unknown, 409 conflict, 413 too large, 500 generic | Mapped to calm banners; 401 keeps the outbox |
| Body | JSON object, max 1 MiB | Client validates lengths before send |
| TLS | Non-loopback bind requires TLS or trusted proxy; server minimum TLS 1.2 | Client prefers platform TLS 1.3; pinning optional |
| Sessions | Access tokens expire; refresh tokens rotate | App refreshes on 401; failed refresh forces re-auth |
| Audit | Every read/write audited; details scrub sensitive keys | Client logger likewise redacts PHI and secrets |
| Idempotency | No `Idempotency-Key` handler | Client sends the header anyway and stamps `[vt:<id>]` in document `summary` |
| Versions / ETags | No ETag or resource version fields | Client SHA-256 checksum of canonical JSON is the local version |
| Checksums | Audit JSON is sort-keyed; no payload checksum header | Local checksum compared on check-in sync |

### Resources used by the patient app

| Patient workflow | Live endpoint | Notes |
|---|---|---|
| Identity | `GET /people/{id}` | Operator supplies patient id with the token |
| Visit tray | `GET /appointments?patient_id=` | `appointment_id`, `starts_at`, `remarks` |
| Messages | `GET /documents?patient_id=` and `POST /documents` | `document_type` `patient-message` or `clinic-message`; body in `text` |
| Check-in | `POST /documents` | `document_type` `patient-check-in`; no dedicated check-in route exists |
| Tasks | Derived from appointments + pending `request.status` on documents | Completion stored locally; check-in writes a document |
| Provider request state | `request` object on document GET/list | Read-only on the patient app |

There is **no** dedicated patient-message, check-in, Idempotency-Key, or ETag API. The mapping above is the honest client contract until a future server change.

Appointment create (`POST /appointments`) uses a caller-supplied `appointment_id`. Retrying the same id yields 409; the client treats a matching existing id as success.

### Optional AI

Python AI chat (`python -m visittray.ai web`, default `127.0.0.1:8765`):

| Route | Role |
|---|---|
| `GET /healthz` | `{"status":"ok","backend_enabled": ...}` when AI is enabled |
| `GET /api/tools` | Bearer token |
| `POST /api/chat` | `{message, history}` → advisory reply |

Kill switch: AI is off unless `REPO_AI_ENABLED=1`; `REPO_AI_DISABLED=1` always wins. When off, AI routes do not exist (404 / process exit 3). The mobile helper is **off by default**, probes health, hides itself when the probe fails, stays read-only, and requires an explicit tap before requesting a summary.

## Offline sync state machine

```
queued → syncing → synced
                 ↘ conflict  (user chooses Keep mine / Keep clinic)
                 ↘ failed    (retry with exponential backoff; never dropped)
failed → queued (user Retry or backoff elapsed)
```

1. Compose writes an outbox row with a client request id **before** any network call.
2. Sync lists documents and skips create when `[vt:<id>]` is already present (dedupe).
3. Check-in compares the cached document-list checksum with `baseChecksum`; mismatch → `conflict`.
4. 401 marks `failed` and asks the patient to sign in; payload stays queued.
5. 5xx / network errors increment attempts and set `nextAttemptAt` (`1,2,4,…,60` seconds).
6. Conflicts are never auto-resolved and never silently discarded.

## Security controls (summary)

See [THREAT_MODEL.md](THREAT_MODEL.md). Tokens and the SQLCipher key live in the vault. Release builds reject cleartext. Logs never include tokens, names, MRNs, or message bodies.
