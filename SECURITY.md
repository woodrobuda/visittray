# Security policy

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
**Non-clinical / research use only — not a medical device; synthetic data only.**

## Reporting

Report suspected vulnerabilities privately to the owner, Roy Woods (Woodrobuda@gmail.com), or via
GitHub private vulnerability reporting. Do not open public issues for undisclosed vulnerabilities
and never include real patient or personal identity data in a report.

## Supported versions

Only the latest commit on the default branch is maintained.

## Security posture (summary)

* Per-actor bearer tokens (stored as SHA-256 digests); roles read < write < admin.
* Tokens expire. Patient tokens are bound to one subject. Cross-patient object access returns 404.
* Audit actor is taken from the authenticated token; reads are audited.
* Request bodies capped at 1 MiB; socket timeouts; strict input validation.
* Non-loopback binding requires TLS (`--tls-cert/--tls-key`) or an explicit trusted-proxy flag.
* SQLite data at rest is **not** encrypted by this software; use encrypted storage.

Full findings, fixes, and residual risks: [docs/SECURITY_ANALYSIS.md](docs/SECURITY_ANALYSIS.md).
