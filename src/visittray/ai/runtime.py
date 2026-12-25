# Copyright 2026 Roy Woods
# Vendored from repo_ai_assistant 0.1.0 (shared AI access core). Keep identical across repositories.
"""Wires an application adapter into the shared AI runtime (tools, audit, auth, backend)."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from .agent import Assistant, proposal_tool
from .audit import AuditLog
from .backend import ChatBackend, backend_from_env
from .killswitch import require_enabled
from .redaction import Redactor
from .security import PrincipalResolver, RateLimiter, TokenStore
from .tools import ROLES, Principal, Tool, ToolRegistry


@dataclass(frozen=True)
class AdapterSpec:
    """What an application contributes: its read-only tools, prompt and approval workflow."""

    app_name: str
    tools: Sequence[Tool]
    system_prompt: str
    how_to_apply: str
    extra_sensitive_keys: Sequence[str] = ()
    principal_resolver: PrincipalResolver | None = None
    notes: Mapping[str, str] = field(default_factory=dict)


@dataclass
class Runtime:
    spec: AdapterSpec
    registry: ToolRegistry
    assistant: Assistant
    tokens: TokenStore
    limiter: RateLimiter
    audit: AuditLog
    # Only build_runtime sets this, after checking the kill switch; a hand-built Runtime fails closed.
    ai_enabled: bool = False

    def stdio_principal(self, env: Mapping[str, str] | None = None) -> Principal:
        source = os.environ if env is None else env
        role = source.get("REPO_AI_MCP_ROLE", "viewer")
        if role not in ROLES:
            raise ValueError("REPO_AI_MCP_ROLE must be viewer or analyst")
        who = source.get("REPO_AI_MCP_PRINCIPAL") or f"local:{source.get('USER', 'unknown')}"
        return Principal(who[:128], role, "mcp")


def build_runtime(
    spec: AdapterSpec,
    env: Mapping[str, str] | None = None,
    backend: ChatBackend | None = None,
    backend_factory: Callable[[Mapping[str, str]], ChatBackend | None] = backend_from_env,
) -> Runtime:
    source = dict(os.environ if env is None else env)
    require_enabled(source)  # kill switch first: nothing (not even an injected backend) is built when off
    key = source.get("REPO_AI_AUDIT_KEY", "")
    audit = AuditLog(source.get("REPO_AI_AUDIT_LOG") or None, key.encode() if key else None)
    redactor = Redactor(spec.extra_sensitive_keys, enabled=source.get("REPO_AI_REDACT", "1") != "0")
    registry = ToolRegistry([*spec.tools, proposal_tool(spec.how_to_apply)], audit, redactor)
    chosen = backend if backend is not None else backend_factory(source)
    try:
        limit = int(source.get("REPO_AI_RATE_LIMIT", "30"))
    except ValueError as exc:
        raise ValueError("REPO_AI_RATE_LIMIT must be an integer") from exc
    return Runtime(
        spec=spec,
        registry=registry,
        assistant=Assistant(registry, chosen, spec.system_prompt),
        tokens=TokenStore.from_spec(source.get("REPO_AI_TOKENS"), spec.principal_resolver),
        limiter=RateLimiter(limit=max(1, limit), window=60.0),
        audit=audit,
        ai_enabled=True,
    )
