# ADR-002: Lean Phase 2 patient channel

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
Research and non-clinical use only. Synthetic data only.

## Status

Accepted for this stacked change after ADR-001.

## Decision

Visittray becomes the patient channel for released synthetic pathway items:

* Patients see only released documents and assigned learning items.
* A service token with explicit scopes delivers releases, learning, identity mapping,
  and care-team rows, and polls first-open events.
* Identity uses a static synthetic map as a placeholder for a later identity service.
* Notifications stay content-free.
* Every synthetic flag is labelled `Synthetic demonstration, not clinical decision support`.

## Deferred

OIDC, field encryption, signed webhooks, media allow-lists, education-session forms,
discharge revocation, and a full conformance suite remain later work. Rust implements
the same routes; header idempotency replay is complete in Python, while Rust relies on
`external_ref` uniqueness for duplicate deliveries.
