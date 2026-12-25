# Copyright 2026 Roy Woods
# Vendored from repo_ai_assistant 0.1.0 (shared AI access core). Keep identical across repositories.
"""Master kill switch for the whole AI access layer: MCP server, web chat and model backend.

AI access is OFF unless ``REPO_AI_ENABLED`` is explicitly set to ``1``/``true``/``yes``/``on``.
``REPO_AI_DISABLED`` is the emergency override: any value other than an explicit false
(``0``/``false``/``no``/``off``) keeps everything off, even when ``REPO_AI_ENABLED=1`` and a model
backend, API key or base URL are configured. When AI is off:

* the ``*-ai`` command refuses every subcommand (exit code 3) before any adapter, database, MCP SDK,
  web server or model client is created;
* ``build_runtime``, the MCP server and the web chat refuse to start, so no tools are registered and
  no chat route exists;
* no model client is constructed, so no outbound model call is possible.

This module uses only the standard library so it can be imported without the optional ``ai`` extra.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

ENABLE_VAR = "REPO_AI_ENABLED"
DISABLE_VAR = "REPO_AI_DISABLED"
EXIT_DISABLED = 3
_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"", "0", "false", "no", "off"})

DISABLED_MESSAGE = (
    f"AI access is disabled. Set {ENABLE_VAR}=1 (and leave {DISABLE_VAR} unset) to enable it; "
    f"{DISABLE_VAR}=1 always keeps it off. Nothing was started and no model was contacted."
)


class AIDisabledError(RuntimeError):
    """Raised when any part of the AI layer is used while the kill switch is off."""

    def __init__(self, message: str = DISABLED_MESSAGE) -> None:
        super().__init__(message)


def ai_enabled(env: Mapping[str, str] | None = None) -> bool:
    """True only if ``REPO_AI_ENABLED`` is explicitly on and ``REPO_AI_DISABLED`` is not set (fail closed)."""
    source = os.environ if env is None else env
    if (source.get(DISABLE_VAR) or "").strip().lower() not in _FALSE:
        return False
    return (source.get(ENABLE_VAR) or "").strip().lower() in _TRUE


def require_enabled(env: Mapping[str, str] | None = None) -> None:
    """Raise :class:`AIDisabledError` unless the AI layer is enabled."""
    if not ai_enabled(env):
        raise AIDisabledError()
