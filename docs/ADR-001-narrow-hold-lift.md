# ADR-001: Narrow feature-hold lift for patient sign-in, expiring tokens, and read events

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
Research and non-clinical use only. Synthetic data only.

## Status

Accepted 2027-01-01 by Roy Woods: lift the visittray hold narrowly for patient sign-in,
expiring tokens, and read events. Also fix the IDOR and the non-expiring tokens.

## Context

Visittray authenticated callers with flat roles (`read` < `write` < `admin`) and SHA-256
bearer tokens that never expired. Any `read` token could fetch any patient record by id.
The patient app asked the operator for a token and a patient id, so object access was not
bound to the caller.

A later phase will add the full patient-channel pathway (clinician release, learning items,
integration with the staff pathway service). That work is out of scope for this decision.

## Decision

1. Add a principal type (`staff` or `patient`) beside the existing role ladder.
2. Bind every patient token to one subject person. Patient requests ignore a differing
   client-supplied patient id. Cross-patient object access returns 404 and is audited.
3. Issue expiring access tokens. Patient sessions also receive a refresh token that
   rotates on use. Reuse of a rotated refresh token revokes the chain.
4. Store only token and enrollment-code hashes.
5. Staff create single-use enrollment codes. Patients exchange a code for tokens.
6. Record content-free read events when a patient opens a document. Staff with `read`
   or higher can view engagement. The server never infers understanding.
7. Keep Python and Rust behaviour aligned. Update the frozen Python baseline on purpose.
8. Leave `core.py` copies in other repositories untouched. Visittray `core.py` now diverges.

## Consequences

* Existing staff tokens keep working after migration and receive an expiry.
* The staff web console still accepts staff tokens only.
* Document release gates, learning items, service-token integration, care-team enforcement,
  and discharge revocation remain deferred.
* AI access stays read-only, off by default, and refuses patient tokens.

## Deferred

Clinician release, learning snapshots, notifications, event outbox polling, care-team
sync, field encryption, OIDC, and rate limits on `/auth/*` are later work.
