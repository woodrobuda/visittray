# Copyright 2026 Roy Woods
# Vendored from repo_ai_assistant 0.1.0 (shared AI access core). Keep identical across repositories.
"""Append-only, hash-chained audit log of every AI tool call.

Each entry records who (principal id, AI role, channel), which tool, when, the outcome and duration,
the argument *names*, and a keyed hash (HMAC-SHA256) of the canonical arguments. Argument values,
tool results, prompts and completions are never written.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from collections import deque
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .tools import Principal

LOG = logging.getLogger("ai_assistant.audit")
GENESIS = "0" * 64


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()


class AuditLog:
    """Writes JSON lines to ``path`` (mode 0600) and keeps the last entries in memory."""

    def __init__(self, path: str | os.PathLike[str] | None = None, key: bytes | None = None, keep: int = 500) -> None:
        self.path = Path(path) if path else None
        self._key = key or secrets.token_bytes(32)
        self._lock = threading.Lock()
        self._recent: deque[dict[str, Any]] = deque(maxlen=keep)
        self._prev = GENESIS
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            os.close(fd)
            self._prev = self._last_hash()

    def _last_hash(self) -> str:
        last = GENESIS
        if self.path is None:
            return last
        with self.path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    last = str(json.loads(line).get("hash", last))
                except ValueError:
                    continue
        return last

    def args_digest(self, arguments: Mapping[str, Any]) -> str:
        return hmac.new(self._key, _canonical(dict(arguments)), hashlib.sha256).hexdigest()[:32]

    def record(
        self,
        *,
        principal: Principal,
        tool: str,
        arguments: Mapping[str, Any] | None,
        outcome: str,
        duration_ms: int,
        event: str = "tool_call",
    ) -> dict[str, Any]:
        args = dict(arguments) if isinstance(arguments, Mapping) else {}
        entry: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "event": event,
            "actor": principal.id,
            "role": principal.role,
            "channel": principal.channel,
            "tool": tool,
            "arg_keys": sorted(str(k)[:40] for k in args)[:20],
            "args_hmac": self.args_digest(args),
            "outcome": outcome,
            "duration_ms": duration_ms,
        }
        with self._lock:
            entry["prev"] = self._prev
            entry["hash"] = hashlib.sha256(self._prev.encode() + _canonical(entry)).hexdigest()
            self._prev = entry["hash"]
            if self.path is not None:
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(entry, sort_keys=True) + "\n")
            self._recent.append(entry)
        LOG.info("ai %s actor=%s tool=%s outcome=%s", event, principal.id, tool, outcome)
        return entry

    def recent(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._recent)


def verify_chain(path: str | os.PathLike[str]) -> bool:
    """Return True when every entry's hash matches its content and the previous entry."""
    prev = GENESIS
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            entry = json.loads(line)
            claimed = entry.pop("hash", "")
            if entry.get("prev") != prev:
                return False
            if hashlib.sha256(prev.encode() + _canonical(entry)).hexdigest() != claimed:
                return False
            prev = claimed
    return True
