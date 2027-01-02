# Visittray security analysis

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0. Analysis date 2026-11-13 (America/New_York).

## 1. Findings and resolutions

| ID | Sev. | Finding (ZIP E evaluation) | Resolution |
|---|---|---|---|
| E-7 | High (availability) | README example fails (NOT NULL) | **Fixed**; `test_readme.py` |
| E-8 | Med | Connection leak, unbounded body, spoofable actor, unaudited reads | **Fixed** via shared core |
| E-12 | Low | No CI/tests/lint; unpinned base image | **Fixed** |
| (new) | Med | Port shipped a populated SQLite database file | **Removed**; `*.sqlite3` ignored |
| (new) | Low | Any person id accepted as decider/requester | **Fixed**; provider role required |
| (new) | Low | Table names interpolated in text helpers | **Removed** |

## 2. Residual risks

| Risk | Rating | Note |
|---|---|---|
| Names, MRNs, document text unencrypted at rest | Medium | Encrypted volume; synthetic data only |
| Patient principals cannot read another patient's objects; staff still see all patients | Low-Med | Care-team enforcement deferred |
| `/auth/*` is not rate limited | Low-Med | High-entropy single-use codes; proxy rate limits recommended |
| Tokens expire; refresh reuse revokes the chain | Low | Rotate staff tokens before expiry |
| Encryption at rest still not provided | Medium | Encrypted volume; synthetic data only |
| Original system's behaviour/controls unknown | n/a | Hold lifted only for the ADR-001 slice |
| Docker image not built here | Info | |

## 5. Local scan results

Run with `scripts/scan.sh` on 2026-11-13 (America/New_York) against commit
`ad3e4f5bf9aa1d9cf791d401526d5cd6103355c2` (the initial import). Raw outputs are in `docs/scan-results/`;
`SUMMARY.json` is machine-readable.

| Tool | Version | Result |
|---|---|---|
| pytest | 9.2.0 (Python 3.13.5; also run on 3.10.22) | 35 passed, 0 failed |
| Ruff | 0.17.5 (rules E,F,W,I,B,S,UP) | All checks passed! |
| Gitleaks | 8.21.2 | history: 1 commit(s), 0 findings; working tree: 0 findings |
| Semgrep | 1.184.0 (p/python, p/secrets, p/security-audit) | 238 rules, 0 findings, 0 errors |
| OSV-Scanner | 1.9.2 | no issues across 77 locked packages (10 + 67); 6 reviewed exceptions (below) |
| Syft | 1.18.1 | SBOM `sbom.cdx.json`, CycloneDX 1.6, 80 components |

**Reviewed OSV exceptions** (`osv-scanner.toml`, expire 2027-02-13): GHSA-5h93-6whr-6q8j,
GHSA-84m7-p3x7-pcfv, GHSA-rwrf-2pqf-9j8j, GHSA-w4fh-qvv9-3v23, GHSA-qx49-fqc8-xw99 (mcp 1.29.0),
GHSA-53pm-wgxf-c6qf (wcmatch 8.5.2) and GHSA-mf5v-w3w3-f6cg, GHSA-xcq7-p3pf-p88h
(opentelemetry-api 1.37.0). These are exact pins of the Semgrep CLI and appear only in
`requirements/ci-tools-requirements.txt`; they are not runtime or development dependencies of
this project and are not exercised by `semgrep scan`. **No runtime or dev dependency has a known
vulnerability.**

Not run locally: GitHub Actions itself (no repository exists yet), Docker image build/scan (no
Docker in the build environment).

