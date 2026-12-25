# Copyright 2026 Roy Woods
# Vendored from repo_ai_assistant 0.1.0 (shared AI access core). Keep identical across repositories.
"""Authentication tokens, rate limiting and network-binding guards for the AI layer."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping

from .tools import ROLES, Principal

PrincipalResolver = Callable[[str, str], Principal | None]
"""Optional hook ``(bearer_token, channel) -> Principal`` that reuses an application's own auth."""

_ENTRY_RE = re.compile(r"^(?P<id>[A-Za-z0-9._@-]{1,64}):(?P<role>[a-z]+):(?P<digest>[0-9a-f]{64})$")
LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


class TokenStore:
    """Bearer tokens held only as SHA-256 digests (``principal:role:sha256`` entries, comma separated)."""

    def __init__(
        self, entries: Mapping[str, tuple[str, str]] | None = None, resolver: PrincipalResolver | None = None
    ) -> None:
        self._entries: dict[str, tuple[str, str]] = dict(entries or {})
        self._resolver = resolver

    @classmethod
    def from_spec(cls, spec: str | None, resolver: PrincipalResolver | None = None) -> TokenStore:
        entries: dict[str, tuple[str, str]] = {}
        for raw in (spec or "").split(","):
            item = raw.strip()
            if not item:
                continue
            match = _ENTRY_RE.fullmatch(item)
            if match is None or match["role"] not in ROLES:
                raise ValueError("REPO_AI_TOKENS entries must look like principal:role:<64 hex sha256>")
            entries[match["digest"]] = (match["id"], match["role"])
        return cls(entries, resolver)

    @property
    def configured(self) -> bool:
        return bool(self._entries) or self._resolver is not None

    def authenticate(self, token: str | None, channel: str) -> Principal | None:
        if not token or len(token) > 4096:
            return None
        digest = hash_token(token)
        found: tuple[str, str] | None = None
        for known, owner in self._entries.items():
            if hmac.compare_digest(known, digest):
                found = owner
        if found is not None:
            return Principal(found[0], found[1], channel)
        if self._resolver is not None:
            return self._resolver(token, channel)
        return None


def bearer(header: str | None) -> str | None:
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    return value.strip() or None


class RateLimiter:
    """Sliding-window limiter: at most ``limit`` events per ``window`` seconds per key."""

    def __init__(self, limit: int = 30, window: float = 60.0, clock: Callable[[], float] = time.monotonic) -> None:
        if limit < 1 or window <= 0:
            raise ValueError("rate limit must be positive")
        self.limit = limit
        self.window = window
        self._clock = clock
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            events = self._events.setdefault(key, deque())
            while events and now - events[0] >= self.window:
                events.popleft()
            if len(events) >= self.limit:
                return False
            events.append(now)
            if len(self._events) > 10_000:
                self._events = {k: v for k, v in self._events.items() if v}
            return True


def is_loopback(host: str) -> bool:
    name = host.strip().lower()
    if name in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(name.strip("[]")).is_loopback
    except ValueError:
        return False


def is_private_or_loopback(host: str) -> bool:
    name = host.strip().lower().strip("[]")
    if is_loopback(name):
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    return address.is_private and not address.is_link_local


def check_bind(host: str, allow_remote: bool) -> None:
    """Refuse to listen on a non-loopback interface unless explicitly allowed."""
    if not is_loopback(host) and not allow_remote:
        raise ValueError(
            "refusing to bind the AI layer to a non-loopback address; pass --allow-remote-bind and put it "
            "behind TLS and your own access controls if you really need this"
        )
