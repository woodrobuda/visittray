# Visittray user manual

Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.

> All names, record numbers, messages and other values in this manual and its screenshots are synthetic examples generated for demonstration. They do not describe real people.

This manual covers the web console first, then the patient mobile app, then (appendix) the API and command-line reference.
The same workflows are available from the Rust port (`rust/`); the Python commands below remain valid.

## Contents

1. Getting started and sign-in
2. Navigation
3. Role-based use cases
4. Workflow use cases
5. Errors and troubleshooting
6. Security and privacy
7. AI kill switch
8. Glossary
9. Patient mobile app
10. Appendix: API, command line and administration reference

## 1. Getting started and sign-in

The Visittray web console covers the directory of patients and providers, appointments,
documents (including provider requests to share a document) and the review queue for documents that
could not be filed automatically. It runs on the same computer as the service:

```bash
python -m visittray create-token --actor staff1 --role write   # read | write | admin
python -m visittray ui         # http://127.0.0.1:8092 (this computer only)
```

Rust port (same database, tokens and roles):

```bash
cd rust && cargo build --release
./target/release/visittray create-token --actor staff1 --role write
./target/release/visittray ui
```

1. Open the address your operator gives you (by default `http://127.0.0.1:8092`).
2. Paste your **API access token** and choose **Sign in**. Treat the token like a password.
3. You arrive at the **Overview**: counts of open review items, pending provider requests and appointments.
4. Choose **Sign out** when you finish. Sessions end after 15 minutes idle, after 8 hours, or when your
   token is revoked or your role changes.

![Figure: Sign-in page](images/ui/01-login.png)

## 2. Navigation

The top bar shows the product name, the pages your role can use, who you are signed in as, and **Sign out**. A yellow banner reminds you that the system holds synthetic data only. Pages adapt to narrow screens and follow your system's light or dark setting. Press Tab once on any page to reveal a **Skip to content** link.

| Menu item | What it shows | Who sees it |
|---|---|---|
| Overview | Counts of open review items, pending provider requests and appointments | All roles |
| Directory | Search patients and providers; person detail with documents and appointments | All roles (adding people: write and admin) |
| Appointments | Appointments by date and person | All roles (booking: write and admin) |
| Documents | Documents, filtered to pending provider requests; document detail and decision | All roles (filing and deciding: write and admin) |
| Review queue | Inbound documents that need a person to file them | All roles (resolving: write, admin) |
| Audit trail | The latest 200 audit events | admin |

![Figure: Overview for staff](images/ui/02-staff-overview.png)

## 3. Role-based use cases

Roles are assigned outside the UI by an administrator. The UI enforces the same rules as the API on the server: hidden menu items are a convenience, not the protection.

| Action | read | write | admin |
|---|---|---|---|
| Search directory, appointments, documents, review queue | yes | yes | yes |
| Add people, book appointments, file documents | no | yes | yes |
| Decide a provider document request (confirmation) | no | yes | yes |
| Resolve a review item (confirmation) | no | yes | yes |
| Audit trail | no | no | yes |

### Viewer (role `read`)

**Can see**

- Directory, appointments, documents and review queue

**Can do**

- Search and read

**Denied**

- Adding people, booking appointments, filing documents, deciding requests or resolving review items (forms hidden; the server answers 403)
- The audit trail (403)

![Figure: A viewer sees a document without the decision form](images/ui/14-viewer-document-read-only.png)

### Staff (role `write`)

**Can see**

- Everything a viewer sees

**Can do**

- Add patients and providers
- Book appointments
- File documents and add review items
- Approve or deny a provider's request to share a document (explicit confirmation)
- Resolve review items (explicit confirmation)

**Denied**

- The audit trail (403)

![Figure: Filing a new document](images/ui/13-new-document-form.png)

### Administrator (role `admin`)

**Can see**

- Everything staff see
- The audit trail

**Can do**

- Everything staff can do

**Denied**

- Token management stays on the command line

![Figure: Audit trail](images/ui/16-admin-audit.png)

## 4. Workflow use cases

Each workflow below is an end-to-end example with synthetic data. Screenshots were taken from a local demo of this branch.

### Staff review a document and decide a provider request

*Who:* staff (role `write`)

1. Choose **Documents** and the filter **Pending provider requests only**.

![Figure: Documents with pending provider requests](images/ui/03-documents-pending.png)

2. Open document **#1** (a synthetic cardiology referral). The page shows the document details and text, and who requested it (provider #5). Approving shares the document with the requesting provider.

![Figure: Document detail](images/ui/04-document-review.png)

3. Under **Decide provider request** choose **Approve** or **Deny**, choose the deciding provider, and tick the confirmation box.

![Figure: Decision with explicit confirmation](images/ui/05-document-decision-confirm.png)

4. Choose **Record decision**. The document's provider request now shows the decision, who decided and when, and the event is audited.

![Figure: Decision recorded](images/ui/06-document-decision-recorded.png)

### Staff work the review queue

*Who:* staff (role `write`)

1. Choose **Review queue**. Each open item says why it needs review (for example *MRN not found*).

![Figure: Review queue](images/ui/07-review-queue.png)

2. Open the item. Use **Find the patient** (searches the directory by the name on the item) and **File as a document** to file it against the right patient.
3. When the document has been filed or discarded, tick the confirmation box and choose **Mark resolved**.

![Figure: Review item with resolve confirmation](images/ui/08-review-item.png)

![Figure: Review item resolved](images/ui/09-review-resolved.png)

### Find a person and their appointments

*Who:* any role

1. Choose **Directory** and search by last name (here *S*).

![Figure: Directory search](images/ui/10-people-search.png)

2. Open a person to see their details, documents and appointments.

![Figure: Person detail](images/ui/11-person-detail.png)

![Figure: Appointments](images/ui/12-appointments.png)

### Dark mode

![Figure: Overview in dark mode](images/ui/02-staff-overview-dark.png)

## 5. Errors and troubleshooting

| What you see | What it means and what to do |
|---|---|
| "That change conflicts with existing data" (409) | The request was already decided, the item already resolved, or the MRN is in use. Reload the page. |
| No **Decide provider request** section on a document | There is no pending request, or your role is read-only. |
| You are sent back to the sign-in page | Your session ended: 15 minutes without activity, 8 hours in total, sign-out, a server restart, or your token was revoked or your role changed. Sign in again. |
| "Your form expired or was not sent from this site" (403) | The page was open too long, you signed in again in another tab, or the form was submitted from another site. Reload the page and repeat the action. |
| "Tick the confirmation box" or "A reason is required" (400) | Consequential actions need the confirmation box ticked and, where shown, a written reason. Nothing was changed. |
| "Not permitted" (403) | Your role does not include this page or action. The navigation only shows what your role can use; ask an administrator if you need more access. |
| "Not found" (404) for a record you expected | The record does not exist or is outside what you are allowed to see. The UI deliberately does not say which, so record ids cannot be probed. |
| "Too many attempts" (429) on sign-in | More than 10 sign-in attempts from your address in a minute. Wait a minute and try again. |
| "Invalid Host header" (400) | The UI was opened under a host name it was not started with. Use the address your administrator gave you (default http://127.0.0.1:<port>). |
| "Something went wrong" (500) | An unexpected error. No details are shown or logged with record values; tell your administrator the time it happened. |

## 6. Security and privacy

* Sign-in sessions are held on the server. Your browser only keeps a random session cookie that scripts
  cannot read (`HttpOnly`, `SameSite=Strict`, and `Secure` when served over HTTPS).
* Every form carries an anti-forgery (CSRF) token, and cross-site submissions are refused.
* Pages run no JavaScript at all. A strict Content Security Policy blocks scripts, framing and remote
  content; all styling is served locally.
* Every value shown is escaped, so text typed into a record cannot run as code in someone else's browser.
* Every record you open is authorized on the server for your role (and, where relevant, your tenant,
  ownership or care relationship). Changing a number in the address bar does not reveal other records.
* Server logs record only the method, the page name and the status code: no record values, names,
  free text or credentials.
* By default the UI listens only on this computer (127.0.0.1). Wider access requires TLS and an explicit
  list of allowed host names.

## 7. AI kill switch

The web UI does not use AI. It never imports or calls the optional AI access layer, and it works the same whether AI access is enabled or disabled. The AI kill switch is unchanged: AI access is **off unless `REPO_AI_ENABLED=1`**, and **`REPO_AI_DISABLED=1` always turns it off**, even when a model URL, model name or API key is configured. With AI disabled, every page and workflow in this manual works exactly as described. See [AI_ACCESS.md](AI_ACCESS.md).

Rust AI is compiled only with `--features ai` and uses the same kill switch. Staff can ask for a review-queue summary, a visit-status explanation, a missing-document checklist, or a draft staff note. Those answers are advisory. A human applies any change in the console. AI never sends messages to patients.

```bash
cd rust && cargo build --release --features ai
export REPO_AI_ENABLED=1
./target/release/visittray ai tools
./target/release/visittray ai web    # http://127.0.0.1:8765
```

## 8. Glossary

| Term | Meaning |
|---|---|
| MRN | Medical record number of a (synthetic) patient |
| Provider request | A provider's request to receive a document; staff approve or deny it |
| Review item | An inbound document that could not be filed automatically and needs a person |
| Directory | Patients and providers known to the system |
| Resolve | Mark a review item done after filing or discarding the document |

## 9. Patient mobile app

Patients sign in with a single-use enrollment code. The app stores the access and refresh
tokens in the device keystore and refreshes the session when the access token expires.
A pasted patient access token still works if `/me` returns a subject patient.
Synthetic demonstration, not clinical decision support.

The Visittray Flutter app (`mobile/`) is for patients on iOS and Android. It is research software,
not a medical device, and is for synthetic data only. Screens show a standing disclaimer.
The illustrated mobile manual is [MOBILE_USER_MANUAL.md](../mobile/docs/MOBILE_USER_MANUAL.md)
and [MOBILE_USER_MANUAL.docx](../mobile/docs/MOBILE_USER_MANUAL.docx).

### Patient (mobile)

**Can see**

- Upcoming visits and instructions for the configured synthetic patient id
- Chronological clinic messages stored as documents
- Check-in tasks and the offline sync queue

**Can do**

- Open the synthetic demo without a server
- Sign in with an operator-issued bearer token (kept in the device Keychain or Keystore)
- Check in for a visit and send a message, including while offline
- Resolve a sync conflict by keeping the local item or the clinic copy
- Set a PIN, unlock with biometrics, and lock the app

**Denied**

- Staff directory search, review-queue filing, and the audit trail
- Changing clinic records except by posting a message or check-in document when the token has `write`
- AI actions that send messages or complete tasks

### Check-in

1. Open **Visits**. Each upcoming appointment shows the time and remarks from `GET /appointments`.
2. Choose **Check in**. The app queues a `patient-check-in` document with a client request id.
3. If the phone is offline, the item stays **queued** and retries later. Nothing is dropped.

### Offline messaging

1. Open **Messages** and write a note. Send works offline: the message appears immediately with delivery state `queued`.
2. When the network returns, the app posts `POST /documents` with `document_type` `patient-message`.
3. Retries reuse the same client id so a duplicate clinic copy is not created.

### Conflict resolution

If the clinic record changed while a check-in was offline, the queue marks the item **conflict**.
Choose **Keep mine** to retry against the new clinic copy, or **Keep clinic** to accept the server state.
The app never silently discards or duplicates the item.

### Biometric lock

On first launch, set a 4–12 digit PIN. Optional Face ID / fingerprint unlock is available when the device supports it.
The app locks when backgrounded and after five idle minutes (configurable in code). Tokens never appear on the lock screen.

### Optional read-only AI

AI is off by default. Turn on **Enable optional read-only AI helper** only when the operator has started the AI web service
with `REPO_AI_ENABLED=1` and without `REPO_AI_DISABLED=1`. If the backend kill switch is off, the helper stays hidden.
A summary is requested only after you tap **Request advisory visit summary**. AI cannot send messages or complete check-in.

## 10. Appendix: API, command line and administration reference

This appendix is the reference manual for the service behind the web UI.

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0. Research and non-clinical use only; synthetic data only.
The original feature hold was lifted narrowly for patient sign-in, expiring tokens, and read events.

### 1. Concepts

* **Person** — `role` `patient`, `provider` or `both`; names, address, phone, birth date, sex,
  language, optional unique `medical_record_number`. Only `first_name` and `last_name` are required.
* **Specialization** — short code assignable to providers.
* **Appointment** — caller-supplied `appointment_id`, patient, provider, `starts_at`, remarks.
* **Document** — patient, provider, type, summary, referring/other provider, text of any length
  (stored in 255-character parts), optional provider request (`requested_by`) awaiting a
  decision (`approved`/`rejected`) by a provider.
* **Review** — a document that could not be linked to a patient, queued for manual reconciliation.

### 2. Configuration and administration

| Setting | How | Default |
|---|---|---|
| Database | `--database` or `VISITTRAY_DATABASE` | `visittray.sqlite3` |
| Bind / TLS | `serve --host --port --tls-cert --tls-key --behind-tls-proxy` | `127.0.0.1:8082` |
| Tokens | `create-token --actor NAME --role read|write|admin`, `list-tokens`, `revoke-token ID` | staff tokens expire after 30 days |
| Patient enrollment | `create-enrollment --person-id ID` or `POST /admin/enrollments` | code shown once; default 24 hours |

### 3. API

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/health` | none | |
| POST | `/auth/enroll` | none | `{code, device_label}` → access and refresh tokens |
| POST | `/auth/refresh` | none | `{refresh_token}`; rotation; reuse revokes the chain |
| POST | `/auth/logout` | any | revokes the token chain |
| GET | `/me` | any | principal type, subject, expiry |
| POST | `/admin/enrollments` | admin | `{person_id, ttl_hours}` |
| GET | `/people?role=&first_name=&last_name=&mrn=&limit=` | read | patients see only themselves |
| POST | `/people` | write | see README example |
| GET | `/people/{id}` | read | |
| POST | `/specializations` | write | `short_name`, `description` |
| POST | `/providers/{id}/specializations` | write | `specialization_id` |
| GET | `/appointments?patient_id=&provider_id=&limit=` | read | |
| POST | `/appointments` | write | `appointment_id`, `patient_id`, `provider_id`, `starts_at`, `remarks` |
| GET | `/documents?patient_id=&provider_id=&limit=` | read | newest first |
| POST | `/documents` | write | `patient_id`, `provider_id`, `document_type`, `summary`, `text`, `requested_by`, `created_at` |
| GET | `/documents/{id}` | read | includes text and request |
| POST | `/documents/{id}/request-decision` | write | `decision`, `decided_by` (provider id); pending requests only |
| POST | `/documents/{id}/read-events` | patient | content-free observed access; `{event_id, session_id, scroll_pct, dwell_seconds, client}` |
| GET | `/patients/{id}/engagement` | staff read | first/last read, counts; "Observed access only. Does not indicate understanding." |
| POST | `/documents/{id}/release` | staff write | makes the document visible to the owning patient |
| GET | `/learning`, `/learning/{id}` | read | assigned learning items; patients see only their own |
| GET | `/notifications` | patient | content-free notices |

Patients see a staff document only after release. Synthetic flags are labelled
`Synthetic demonstration, not clinical decision support`.
| GET | `/reviews?status=open|resolved&limit=` | read | |
| POST | `/reviews` | write | `provider_name`, `referred_provider`, `patient_name`, `patient_mrn`, `document_date`, `summary`, `document_type`, `failure_reason`, `text` |
| GET | `/reviews/{id}` | read | |
| POST | `/reviews/{id}/resolve` | write | |
| GET | `/audit?entity_type=&entity_id=&limit=` | admin | |

Status codes: 400 invalid, 401 token, 403 role, 404 unknown, 405 method, 409 duplicate
(MRN, appointment id, specialization), 413 body too large.

### 4. Docker

`docker compose up --build -d`; create tokens with
`docker compose exec visittray python -m visittray --database /data/visittray.sqlite3 create-token --actor clerk1 --role write`.

---

Copyright 2026 Roy Woods. Synthetic example data only.
