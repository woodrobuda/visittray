# Security scan notes for the Rust port

Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
Not a medical device. No real PHI.

## Scope

This note covers the Rust workspace in `rust/` and the unchanged Python CI jobs. The repository
stays private. The existing `LICENSE` file is unchanged.

## Rust gates

| Check | Command | Result on this branch |
|---|---|---|
| Format | `cargo fmt --check` | pass |
| Clippy | `cargo clippy --all-targets --all-features -- -D warnings` | pass |
| Tests | `cargo test --all-features` | 28 passed |
| Parity | `python rust/parity/check.py --check` | 0 gap / 0 fail |
| Advisories | `cargo audit` | no vulnerabilities |
| Licenses / bans / sources | `cargo deny check` | pass; dependency licenses are OSI-approved |

`sqlx` 0.9.1 is locked with `libsqlite3-sys` 0.39.1 (bundled SQLite 3.54.1) so
`RUSTSEC-2026-0459` / CVE-2026-119375 does not apply. Date-time handling uses the `time` crate.

## Python and repository scanners

Existing CI jobs stay in place: pytest (3.10 / 3.12 / 3.13), ruff, gitleaks, semgrep, osv-scanner
and the Syft SBOM. New parity scripts under `rust/parity/` pass `ruff check .`.

Reviewed OSV exceptions in `osv-scanner.toml` keep the existing 2027-02-13 time box. CI reported
two additional CI-only Semgrep pins: `GHSA-qx49-fqc8-xw99` (`mcp` 1.29.0) and
`GHSA-53pm-wgxf-c6qf` (`wcmatch` 8.5.2). Both packages appear only in
`requirements/ci-tools-requirements.txt`, are not runtime or development dependencies, and are
not exercised by `semgrep scan`. Matching time-boxed ignores were added.

## Application controls carried into Rust

* Bearer tokens stored as SHA-256 digests; actor comes from the token.
* Role checks read < write < admin; body cap 1 MiB; generic 500.
* Non-loopback bind requires TLS material or `--behind-tls-proxy`.
* UI: HttpOnly SameSite=Strict session cookie, CSRF token, Host allow-list, HTML escape, CSP with no script source.
* AI: compile-time `--features ai`, runtime `REPO_AI_ENABLED=1`, `REPO_AI_DISABLED=1` wins, read-only SQLite, advisory output only, never sends messages to patients.

## Residual risks

* SQLite files are not encrypted at rest.
* Any `read` token can read every record (same as the Python service).
* UI sessions are in memory.
* A configured remote model backend would receive already-minimised tool results; prefer a local OpenAI-compatible endpoint.

---

Copyright 2026 Roy Woods.
