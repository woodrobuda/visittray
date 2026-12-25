#!/usr/bin/env bash
# Local security gate. Copyright 2026 Roy Woods.
# Tools: GITLEAKS, OSV_SCANNER, SYFT env vars may point at binaries; semgrep and ruff from PATH.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=${OUT:-docs/scan-results}
mkdir -p "$OUT"
GITLEAKS=${GITLEAKS:-gitleaks}; OSV_SCANNER=${OSV_SCANNER:-osv-scanner}; SYFT=${SYFT:-syft}
status=0
ruff check . > "$OUT/ruff.txt" 2>&1 || status=1
python -m pytest -p no:cacheprovider > "$OUT/pytest.txt" 2>&1 || status=1
"$GITLEAKS" detect --source . --log-opts=--all --redact --no-banner \
  --report-format json --report-path "$OUT/gitleaks-history.json" > "$OUT/gitleaks-history.log" 2>&1 || status=1
"$GITLEAKS" detect --source . --no-git --redact --no-banner \
  --report-format json --report-path "$OUT/gitleaks-tree.json" > "$OUT/gitleaks-tree.log" 2>&1 || status=1
semgrep scan --config p/python --config p/secrets --config p/security-audit  --metrics=off \
  --error --json -o "$OUT/semgrep.json" . > "$OUT/semgrep.log" 2>&1 || status=1
"$OSV_SCANNER" --config=osv-scanner.toml --lockfile=requirements.txt:requirements/dev-requirements.txt --lockfile=requirements.txt:requirements/ai-requirements.txt --lockfile=requirements.txt:requirements/ci-tools-requirements.txt --format table > "$OUT/osv-scanner.txt" 2>&1 || status=1
"$SYFT" scan dir:. --exclude ./docs/scan-results --exclude ./.git -o cyclonedx-json="$OUT/sbom.cdx.json" \
  > "$OUT/syft.log" 2>&1 || status=1
exit $status
