#!/usr/bin/env bash
# Regenerate the hashed lockfiles. Copyright 2026 Roy Woods.
set -euo pipefail
cd "$(dirname "$0")/.."
uv pip compile pyproject.toml --generate-hashes --universal --python-version 3.10 \
  -o requirements/runtime-requirements.txt
uv pip compile pyproject.toml --extra dev --generate-hashes --universal --python-version 3.10 \
  -o requirements/dev-requirements.txt
uv pip compile pyproject.toml --extra ai --generate-hashes --universal --python-version 3.10 \
  -o requirements/ai-requirements.txt
uv pip compile requirements/ci-tools.in --generate-hashes --python-version 3.12 \
  --python-platform x86_64-manylinux_2_28 -o requirements/ci-tools-requirements.txt
