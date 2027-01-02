# Visittray patient-channel integration contract

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
Research and non-clinical use only. Synthetic data only.

This contract is for the staff pathway service that delivers released items to Visittray.
Visittray does not call that service. The pathway service authenticates with a Visittray
service token and polls the event feed.

## Authentication

Create a service token (never admin):

```bash
python -m visittray create-token --actor pathway --role write
```

Then set `principal_type=service` and scopes with the helper used in tests, or insert via
the store API. Required scopes:

| Scope | Routes |
|---|---|
| `documents.write` | `POST /integrations/documents` |
| `learning.write` | `PUT /integrations/learning-items/{external_ref}` |
| `people.write` | `PUT /integrations/identity-map` |
| `care_team.write` | `PUT /integrations/care-team` |
| `events.read` | `GET /integrations/events` |

Send `Authorization: Bearer <service-token>`. Staff and patient tokens receive 403.

## Identity mapping

`PUT /integrations/identity-map`

```json
{ "external_ref": "SM-P-001", "person_id": 1 }
```

This static synthetic map is a placeholder for a later identity service. Integration
payloads may send `patient_ref` instead of `patient_id`.

## Release a document or synthetic flag

`POST /integrations/documents`  
Header: `Idempotency-Key: rel-0001` (optional but recommended)

```json
{
  "patient_ref": "SM-P-001",
  "provider_id": 2,
  "document_type": "diagnosis-notice",
  "external_ref": "flag-1",
  "summary": "Condition flag",
  "text": "Synthetic education text",
  "release": true
}
```

Allowed types: `visit-summary`, `lab-summary`, `diagnosis-notice`, `education-plan`,
`clinic-message`. A `diagnosis-notice` summary is labelled
`Synthetic demonstration, not clinical decision support`.

Same `external_ref` returns the original document. Same idempotency key and body returns
the original response. Same key and a different body returns 400.

A service token can set `release: true` on this integration route. Staff still release
ordinary documents with `POST /documents/{id}/release`.

## Learning items

`PUT /integrations/learning-items/{external_ref}`

```json
{
  "patient_id": 1,
  "slug": "basics",
  "revision": 1,
  "title": "Basics",
  "body": "Plain text",
  "body_sha256": "<sha256 of body>"
}
```

Wrong hash: 400. Repeat of the same patient and reference returns the existing item
without the body.

## Care team

`PUT /integrations/care-team`

```json
{ "provider_id": 2, "patient_id": 1, "active": true }
```

Set `VISITTRAY_ENFORCE_CARE_TEAM=1` to restrict staff tokens that are bound to a provider.
Admin tokens still see every patient.

## Event feed

`GET /integrations/events?after=<event_id>&limit=100`

```json
{
  "events": [
    {
      "event_id": 4,
      "event_type": "learning.first_open",
      "entity_type": "learning",
      "entity_id": "7",
      "patient_id": 1,
      "payload": { "item_id": 7, "patient_id": 1 },
      "created_at": "2027-01-02T12:00:00+00:00"
    }
  ],
  "next_after": 4
}
```

Payloads carry identifiers and types only. First-open events are `document.first_open`
and `learning.first_open`. Observed access only. Does not indicate understanding.

## Errors

| Status | Meaning |
|---|---|
| 400 | Invalid body, hash mismatch, or idempotency conflict |
| 401 | Missing or expired token |
| 403 | Wrong principal or missing scope |
| 404 | Unknown patient, document, or mapping |
| 409 | Conflicting unique data |

## Notifications

Patients read `GET /notifications`. Text is content-free, for example
`A new result is available` or `A new learning item is available`.
