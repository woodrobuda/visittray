# Copyright 2026 Roy Woods
# Vendored from repo_ai_assistant 0.1.0 (shared AI access core). Keep identical across repositories.
"""Read-only tool layer shared by the MCP server and the web chat UI.

Every tool is declared read-only. The registry refuses to register a tool that is not, or whose name
looks like a write operation, so a later edit cannot quietly add a mutating tool. Each call is
role-checked, its arguments validated against the tool's JSON schema, its output redacted, and the
call recorded in the audit log (argument values are hashed, never stored).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .audit import AuditLog
    from .redaction import Redactor

ROLES: tuple[str, ...] = ("viewer", "analyst")
CHANNELS: frozenset[str] = frozenset({"mcp", "web", "cli", "test"})
TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
WRITE_VERBS = (
    "add",
    "apply",
    "approve",
    "assign",
    "book",
    "cancel",
    "commit",
    "create",
    "decide",
    "delete",
    "discharge",
    "drop",
    "exec",
    "execute",
    "grant",
    "import",
    "insert",
    "link",
    "merge",
    "migrate",
    "post",
    "publish",
    "put",
    "reject",
    "remove",
    "resolve",
    "revoke",
    "rotate",
    "send",
    "set",
    "submit",
    "unlink",
    "unmerge",
    "update",
    "upsert",
    "write",
)
_WRITE_NAME_RE = re.compile(r"(?:^|_)(?:" + "|".join(WRITE_VERBS) + r")(?:_|$)")
MAX_RESULT_CHARS = 60_000


class ToolError(Exception):
    """A safe, user-facing tool failure. The message must not contain record values."""


class ToolDeniedError(ToolError):
    """The principal's role does not allow this tool."""


@dataclass(frozen=True)
class Principal:
    """Who is calling: an identifier, an AI role (viewer < analyst) and the channel used."""

    id: str
    role: str
    channel: str

    def __post_init__(self) -> None:
        if self.role not in ROLES:
            raise ValueError(f"role must be one of {', '.join(ROLES)}")
        if self.channel not in CHANNELS:
            raise ValueError("unknown channel")
        if not self.id or len(self.id) > 128:
            raise ValueError("principal id must be 1-128 characters")

    def has(self, role: str) -> bool:
        return ROLES.index(self.role) >= ROLES.index(role)


ToolHandler = Callable[..., Any]
"""``handler(args)``, or ``handler(args, principal)`` when the tool is ``principal_aware``."""


@dataclass(frozen=True)
class Tool:
    """A read-only operation the assistant may run. ``parameters`` is a JSON-schema object."""

    name: str
    description: str
    handler: ToolHandler
    parameters: Mapping[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    min_role: str = "viewer"
    read_only: bool = True
    principal_aware: bool = False

    def __post_init__(self) -> None:
        if not TOOL_NAME_RE.fullmatch(self.name):
            raise ValueError("tool names must match ^[a-z][a-z0-9_]{1,63}$")
        if self.read_only is not True:
            raise ValueError(f"tool {self.name!r} is not read-only; only read-only tools may be registered")
        if _WRITE_NAME_RE.search(self.name):
            raise ValueError(f"tool name {self.name!r} looks like a write operation; the AI layer is read-only")
        if self.min_role not in ROLES:
            raise ValueError("min_role must be a known role")
        if self.parameters.get("type") != "object":
            raise ValueError("tool parameters must be a JSON-schema object")
        if self.parameters.get("additionalProperties", False) is not False:
            raise ValueError("tool parameters must set additionalProperties to false")

    def schema(self) -> dict[str, Any]:
        params = dict(self.parameters)
        params.setdefault("properties", {})
        params["additionalProperties"] = False
        return params


# -- argument validation (subset of JSON schema; messages name fields, never echo values) ---------------
_SIMPLE_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "array": (list,),
    "object": (dict,),
}


def _check_type(name: str, value: Any, spec: Mapping[str, Any]) -> None:
    expected = spec.get("type", "string")
    types = _SIMPLE_TYPES.get(expected)
    if types is None:
        raise ToolError(f"argument {name!r} has an unsupported schema type")
    if isinstance(value, bool) and expected in ("integer", "number"):
        raise ToolError(f"argument {name!r} must be {expected}")
    if not isinstance(value, types):
        raise ToolError(f"argument {name!r} must be {expected}")


def _check_bounds(name: str, value: Any, spec: Mapping[str, Any]) -> None:
    if "enum" in spec and value not in spec["enum"]:
        raise ToolError(f"argument {name!r} must be one of the allowed values")
    if isinstance(value, str) and len(value) > int(spec.get("maxLength", 500)):
        raise ToolError(f"argument {name!r} is too long")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in spec and value < spec["minimum"]:
            raise ToolError(f"argument {name!r} is below the minimum")
        if "maximum" in spec and value > spec["maximum"]:
            raise ToolError(f"argument {name!r} is above the maximum")
    if isinstance(value, list):
        if len(value) > int(spec.get("maxItems", 50)):
            raise ToolError(f"argument {name!r} has too many items")
        item_spec = spec.get("items", {"type": "string"})
        for item in value:
            _check_type(name, item, item_spec)
            _check_bounds(name, item, item_spec)


def validate_arguments(schema: Mapping[str, Any], arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Validate ``arguments`` against a tool schema and apply defaults."""
    if not isinstance(arguments, Mapping):
        raise ToolError("arguments must be an object")
    properties: Mapping[str, Any] = schema.get("properties", {})
    unknown = sorted(set(arguments) - set(properties))
    if unknown:
        raise ToolError("unknown argument(s): " + ", ".join(repr(k)[:40] for k in unknown[:5]))
    missing = [k for k in schema.get("required", []) if arguments.get(k) is None]
    if missing:
        raise ToolError("missing argument(s): " + ", ".join(missing))
    clean: dict[str, Any] = {}
    for name, spec in properties.items():
        if arguments.get(name) is None:
            if "default" in spec:
                clean[name] = spec["default"]
            continue
        value = arguments[name]
        _check_type(name, value, spec)
        _check_bounds(name, value, spec)
        clean[name] = value
    return clean


def _jsonable(value: Any) -> Any:
    try:
        text = json.dumps(value, default=str, sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise ToolError("tool returned a value that cannot be serialised") from exc
    if len(text) > MAX_RESULT_CHARS:
        raise ToolError("tool result is too large; narrow the query (use a smaller limit)")
    return json.loads(text)


class ToolRegistry:
    """Holds the read-only tools and is the single entry point for running them."""

    def __init__(self, tools: Iterable[Tool], audit: AuditLog, redactor: Redactor) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools:
            if tool.name in self._tools:
                raise ValueError(f"duplicate tool {tool.name!r}")
            self._tools[tool.name] = tool
        self.audit = audit
        self.redactor = redactor

    def names(self) -> list[str]:
        return sorted(self._tools)

    def get(self, name: str) -> Tool:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolError("unknown tool")
        return tool

    def available(self, principal: Principal) -> list[Tool]:
        return [t for _, t in sorted(self._tools.items()) if principal.has(t.min_role)]

    def call(self, principal: Principal, name: str, arguments: Mapping[str, Any] | None = None) -> Any:
        """Run one read-only tool for ``principal``; returns a redacted, JSON-compatible value."""
        started = time.monotonic()
        args: Mapping[str, Any] = arguments if arguments is not None else {}
        tool_name = name if isinstance(name, str) and TOOL_NAME_RE.fullmatch(name) else "<invalid>"
        outcome = "error"
        try:
            tool = self.get(name)
            if not principal.has(tool.min_role):
                outcome = "denied"
                raise ToolDeniedError(f"the {tool.min_role!r} AI role is required for {tool.name!r}")
            clean = validate_arguments(tool.schema(), args)
            try:
                raw = tool.handler(clean, principal) if tool.principal_aware else tool.handler(clean)
            except ToolError:
                raise
            except (LookupError, ValueError, TypeError, PermissionError) as exc:
                raise ToolError(f"{tool.name} failed: {type(exc).__name__}") from exc
            result = self.redactor.value(_jsonable(raw))
            outcome = "ok"
            return result
        finally:
            self.audit.record(
                principal=principal,
                tool=tool_name,
                arguments=args,
                outcome=outcome,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
