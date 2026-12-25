# Copyright 2026 Roy Woods
# Vendored from repo_ai_assistant 0.1.0 (shared AI access core). Keep identical across repositories.
"""Pluggable OpenAI-compatible chat backend (OpenAI, Azure-compatible gateways, Ollama, vLLM, LM Studio...).

Off by default. No client is constructed and nothing is sent anywhere unless the master kill switch is on
(``REPO_AI_ENABLED=1`` and ``REPO_AI_DISABLED`` unset, see ``killswitch.py``) and ``REPO_AI_BASE_URL`` and
``REPO_AI_MODEL`` are set. The kill switch always beats a configured URL, model or API key.
Loopback endpoints (local models) are allowed over plain HTTP; any other host
must use HTTPS *and* be explicitly allowed with ``REPO_AI_ALLOW_REMOTE_BACKEND=1`` because data, even
redacted synthetic data, would leave the machine.
"""

from __future__ import annotations

import http.client
import json
import ssl
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlsplit

from .killswitch import ai_enabled
from .security import is_private_or_loopback

MAX_RESPONSE_BYTES = 2_000_000


class BackendError(RuntimeError):
    """The model backend failed; the message never includes response bodies or credentials."""


class BackendDisabledError(BackendError):
    """No backend is configured (the default)."""


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class BackendConfig:
    enabled: bool = False
    base_url: str = ""
    model: str = ""
    api_key: str = field(default="", repr=False)
    allow_remote: bool = False
    timeout: float = 60.0
    temperature: float = 0.1
    max_tokens: int = 800

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> BackendConfig:
        try:
            timeout = float(env.get("REPO_AI_TIMEOUT", "60"))
            max_tokens = int(env.get("REPO_AI_MAX_TOKENS", "800"))
        except ValueError as exc:
            raise BackendError("REPO_AI_TIMEOUT / REPO_AI_MAX_TOKENS must be numbers") from exc
        key_var = env.get("REPO_AI_API_KEY_ENV", "REPO_AI_API_KEY")
        return cls(
            enabled=ai_enabled(env),
            base_url=env.get("REPO_AI_BASE_URL", "").strip(),
            model=env.get("REPO_AI_MODEL", "").strip(),
            api_key=env.get(key_var, ""),
            allow_remote=_truthy(env.get("REPO_AI_ALLOW_REMOTE_BACKEND")),
            timeout=max(1.0, min(timeout, 600.0)),
            max_tokens=max(16, min(max_tokens, 8192)),
        )

    def endpoint(self) -> tuple[str, str, int, str]:
        """Validate and return (scheme, host, port, path prefix)."""
        if not self.enabled:
            raise BackendDisabledError("AI access is disabled (kill switch: REPO_AI_ENABLED/REPO_AI_DISABLED)")
        if not self.base_url or not self.model:
            raise BackendDisabledError("REPO_AI_BASE_URL and REPO_AI_MODEL must both be set")
        parts = urlsplit(self.base_url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise BackendError("REPO_AI_BASE_URL must be an http(s) URL")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise BackendError("REPO_AI_BASE_URL must not contain credentials, a query or a fragment")
        host = parts.hostname
        local = is_private_or_loopback(host)
        if not local and not self.allow_remote:
            raise BackendError(
                "refusing a non-local model endpoint; set REPO_AI_ALLOW_REMOTE_BACKEND=1 after confirming the "
                "provider may receive this data"
            )
        if not local and parts.scheme != "https":
            raise BackendError("remote model endpoints must use https")
        port = parts.port or (443 if parts.scheme == "https" else 80)
        return parts.scheme, host, port, parts.path.rstrip("/")


class ChatBackend(Protocol):
    def complete(self, messages: Sequence[Mapping[str, Any]], tools: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Return the assistant message (``{"role": "assistant", "content": ..., "tool_calls": [...]}``)."""
        ...


class OpenAICompatibleBackend:
    """Minimal ``POST {base_url}/chat/completions`` client using only the standard library."""

    def __init__(self, config: BackendConfig) -> None:
        self.scheme, self.host, self.port, self.prefix = config.endpoint()
        self.config = config

    def _connection(self) -> http.client.HTTPConnection:
        if self.scheme == "https":
            # Certificate and hostname verification are on: ssl.create_default_context() is passed explicitly.
            context = ssl.create_default_context()
            # nosemgrep: python.lang.security.audit.httpsconnection-detected.httpsconnection-detected
            return http.client.HTTPSConnection(self.host, self.port, timeout=self.config.timeout, context=context)
        return http.client.HTTPConnection(self.host, self.port, timeout=self.config.timeout)

    def complete(self, messages: Sequence[Mapping[str, Any]], tools: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        if not self.config.enabled:  # defence in depth: never open a connection while disabled
            raise BackendDisabledError("AI access is disabled (kill switch: REPO_AI_ENABLED/REPO_AI_DISABLED)")
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": list(messages),
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "stream": False,
        }
        if tools:
            payload["tools"] = list(tools)
            payload["tool_choice"] = "auto"
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        conn = self._connection()
        try:
            conn.request("POST", f"{self.prefix}/chat/completions", body=json.dumps(payload), headers=headers)
            response = conn.getresponse()
            body = response.read(MAX_RESPONSE_BYTES + 1)
        except (OSError, http.client.HTTPException) as exc:
            raise BackendError(f"model backend unreachable ({type(exc).__name__})") from exc
        finally:
            conn.close()
        if len(body) > MAX_RESPONSE_BYTES:
            raise BackendError("model backend response too large")
        if response.status != 200:
            raise BackendError(f"model backend returned HTTP {response.status}")
        try:
            message = json.loads(body)["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise BackendError("model backend returned an unexpected response") from exc
        if not isinstance(message, dict):
            raise BackendError("model backend returned an unexpected response")
        return message


def backend_from_env(env: Mapping[str, str]) -> OpenAICompatibleBackend | None:
    """Return a configured backend, or None when AI is disabled (the default) or no model is configured.

    The kill switch is checked first, so a configured base URL, model or API key can never re-enable it.
    """
    if not ai_enabled(env):
        return None
    config = BackendConfig.from_env(env)
    if not config.base_url and not config.model:
        return None  # AI enabled for MCP tools only; the web chat answers 503 "no model configured"
    return OpenAICompatibleBackend(config)
