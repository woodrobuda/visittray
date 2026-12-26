# Visittray mobile threat model

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
**Non-clinical / research use only — not a medical device. Synthetic data only.**

Scope: the Flutter patient app in `mobile/`, talking to the live visittray API. Assets: bearer tokens, SQLCipher key, cached appointments/documents, outbox payloads, PIN hash.

## STRIDE

| Threat | Example | Mitigation | Residual risk |
|---|---|---|---|
| Spoofing | Stolen token used from another device | Token in Keychain/Keystore; PIN/biometric lock; idle + background lock | Tokens do not expire server-side; operator must revoke |
| Tampering | MITM alters a message | HTTPS, optional SPKI pins, reject invalid certs, no cleartext in release | First-use pin configuration is operator-owned |
| Repudiation | Patient denies sending a check-in | Server audit log with token actor; client request id stamped on documents | Device clock is not a trusted timestamp |
| Information disclosure | Screenshot, backup, logs, app switcher | FLAG_SECURE; allowBackup false; iOS backup exclusion + privacy shield; redacting logger | Shoulder surfing on unlocked device; OS accessibility screenshots on some devices |
| Denial of service | Offline retry storm | Exponential backoff capped at 60s; user-visible failed state | A hostile network can still delay sync |
| Elevation of privilege | Read token used to POST | Server enforces roles; UI cannot bypass 403 | Any `read` token can still read every record (server residual, documented in SECURITY_ANALYSIS.md) |

## TLS and pinning

* Release Android: `usesCleartextTraffic=false` and `network_security_config.xml` denies HTTP.
* Debug Android: cleartext only for `127.0.0.1`, `localhost`, and `10.0.2.2`.
* iOS ATS: arbitrary loads off; local networking allowed for research servers.
* Dart `TlsPolicy` rejects HTTP unless debug loopback is allowed.
* Optional pins: SHA-256 of the peer certificate DER, supplied as `VISITTRAY_TLS_PINS`. Mismatch aborts the request.
* Invalid certificates are never accepted (`badCertificateCallback` returns false).
* Platform stacks negotiate TLS 1.2+; TLS 1.3 is used when the OS and server support it. The Python server currently sets a TLS 1.2 minimum.

## Keychain / Keystore

`flutter_secure_storage` stores the bearer token, SQLCipher passphrase, and PIN salt/hash.

* iOS: `first_unlock_this_device`, not synchronizable (no iCloud Keychain).
* Android: AES-GCM storage cipher, RSA-OAEP key wrap, backup migration off.

## Encrypted local database

SQLCipher (`sqflite_sqlcipher`) holds the person cache, appointments, documents, completed tasks, and outbox. The passphrase is generated on device and stored only in the vault. If SQLCipher cannot open, the process falls back to an in-memory store for that session rather than writing plaintext files.

## Backup and screenshot protection

* Android `FLAG_SECURE` blocks screenshots and recents thumbnails.
* `android:allowBackup="false"` plus data-extraction rules exclude cloud backup and device transfer.
* iOS privacy shield covers the window when the scene resigns active.
* iOS Documents directory is marked `NSURLIsExcludedFromBackupKey`.

## Logging hygiene

`RedactingLogger` replaces sensitive keys and token-like strings. HTTP logs record method, path, and status only. Message bodies, names, MRNs, and Authorization headers are never written.

## App lock

A 4–12 digit PIN is stored as salted SHA-256. Optional biometrics unlock the same session. The app locks on background and after a configurable idle timeout (default 5 minutes).

## AI

The helper is off by default, read-only, and hidden when `/healthz` or chat routes are missing (backend kill switch). A human must tap to request a summary. The app never lets AI send a message or complete check-in.

## Residual risks

* The live API has no per-patient authorization; token scope is an operator control.
* Client-side idempotency stamps are a convention until the server honours `Idempotency-Key`.
* Jailbroken/rooted devices can defeat Keystore guarantees.
* Synthetic-data policy is procedural; the app cannot detect real PHI typed by a user.
