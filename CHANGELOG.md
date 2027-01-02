# Changelog

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

## Unreleased

### Changed
- Narrow feature-hold lift (ADR-001): patient principals, expiring tokens, object
  authorization, and content-free read events. Visittray `core.py` now diverges from
  copies in other repositories, which were left unchanged.
- Removed leftover legacy product names from documentation, notices, the AI summary tool, and
  web-console screenshots.

### Added
- Patient enrollment codes, refresh-token rotation, schema migrations, and a
  route-by-principal authorization matrix test used as a CI gate.
- Flutter patient sign-in with enrollment codes and automatic token refresh.
- Phase 2 patient channel: clinician release, learning items, content-free notifications,
  service-token integration, care-team rows, and a pollable first-open event feed.

### Added
- Patient-facing Flutter iOS/Android app in `mobile/` with Keychain/Keystore token storage,
  SQLCipher offline cache and outbox, PIN/biometric lock, TLS policy, and optional read-only AI
  helper that respects the backend kill switch. Research and non-clinical use only; synthetic
  data only.
- Illustrated mobile user manual (`mobile/docs/MOBILE_USER_MANUAL.md` and `.docx`) with Flutter
  widget screenshots of the patient workflows.

## 0.2.0 — 2026-12-25 (Initial public Apache-2.0 release)

### Added
- Public Apache-2.0 release of **Visittray** (`woodrobuda/visittray`), a Python and Rust
  patient/provider directory, appointments, documents, and review-queue service for research and
  non-clinical use with synthetic data only.
- Hardened core: per-actor SHA-256 hashed bearer tokens with `read`/`write`/`admin` roles, read
  auditing, 1 MiB body cap, timeouts, safe access logs, and TLS/trusted-proxy enforcement.
- Optional read-only advisory AI access layer (`visittray.ai` / Rust `ai` feature), off by
  default with `REPO_AI_ENABLED` / `REPO_AI_DISABLED` kill switch.
- Full Rust port (`rust/`) with differential golden parity harness, `cargo audit`, and `cargo deny`.
