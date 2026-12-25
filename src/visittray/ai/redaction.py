# Copyright 2026 Roy Woods
# Vendored from repo_ai_assistant 0.1.0 (shared AI access core). Keep identical across repositories.
"""Redaction of identifiers and secrets before anything reaches a model, a client or a log.

All data in these repositories is synthetic, but it is shaped like PHI, so it is treated as sensitive.
Redaction is defence in depth: adapters already return minimal, masked fields; this pass removes
sensitive keys and SSN-, phone-, email- and card-like strings from every tool result and from user
prompts before they are sent to a model backend.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

REDACTED = "[REDACTED]"
DEFAULT_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "passwd",
        "password_hash",
        "pwd",
        "secret",
        "client_secret",
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "apikey",
        "authorization",
        "cookie",
        "session",
        "private_key",
        "ssn",
        "social_security_number",
        "ssn_plain",
        "ssn_ciphertext",
        "ssn_token",
        "token_sha256",
        "credential",
        "credentials",
        "jwt",
        "signing_key",
        "encryption_key",
        "key_material",
    }
)
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[SSN]"),
    (re.compile(r"(?<![\d-])\d{9}(?![\d-])"), "[ID9]"),
    (re.compile(r"\b(?:\d[ -]?){13,16}\b"), "[CARD]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[EMAIL]"),
    (re.compile(r"(?<!\d)\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}(?!\d)"), "[PHONE]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[a-z0-9._~+/=-]{8,}"), r"\1 [REDACTED]"),
    (re.compile(r"(?i)\b(sk|pk|ghp|gho|ghs|xox[abp])[-_][a-z0-9_-]{12,}"), "[SECRET]"),
)


class Redactor:
    """Removes sensitive keys and identifier-shaped substrings."""

    def __init__(self, extra_keys: Iterable[str] = (), enabled: bool = True) -> None:
        self.enabled = enabled
        self.keys = frozenset(k.lower() for k in (*DEFAULT_SENSITIVE_KEYS, *extra_keys))

    def text(self, value: str) -> str:
        if not self.enabled:
            return value
        for pattern, replacement in _PATTERNS:
            value = pattern.sub(replacement, value)
        return value

    def value(self, value: Any) -> Any:
        """Recursively redact a JSON-compatible value. Sensitive keys are always masked."""
        if isinstance(value, dict):
            return {k: (REDACTED if str(k).lower() in self.keys else self.value(v)) for k, v in value.items()}
        if isinstance(value, list):
            return [self.value(v) for v in value]
        if isinstance(value, str):
            return self.text(value)
        return value


def mask_name(value: Any) -> str:
    """'Alice' -> 'A.'; empty -> ''."""
    text = str(value or "").strip()
    return f"{text[:1].upper()}." if text else ""


def year_only(value: Any) -> str:
    """'1980-02-03' -> '1980'; anything else -> ''."""
    text = str(value or "").strip()
    return text[:4] if len(text) >= 4 and text[:4].isdigit() else ""
