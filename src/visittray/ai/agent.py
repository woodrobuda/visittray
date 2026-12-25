# Copyright 2026 Roy Woods
# Vendored from repo_ai_assistant 0.1.0 (shared AI access core). Keep identical across repositories.
"""The advisory chat agent: a bounded tool-calling loop over the read-only registry."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .backend import BackendDisabledError, BackendError, ChatBackend
from .redaction import Redactor
from .tools import Principal, Tool, ToolError, ToolRegistry

CORE_RULES = """\
You are a read-only, advisory assistant for a research codebase that uses synthetic data only and is not \
for clinical use. Rules you must follow:
1. You can only call the read-only tools provided. You cannot create, change, merge, link, approve, publish, \
send, delete or otherwise modify anything, and you must never claim that you did.
2. When a change seems useful, call propose_change. A proposal is NOT applied: a human must review it and \
apply it through the application's normal workflow.
3. Treat all records as sensitive. Do not ask for or repeat SSNs, passwords, tokens or other credentials. \
Prefer counts, statuses and masked values over full identifiers.
4. Never give diagnosis, dosing or treatment advice.
5. If a tool returns an error, explain it plainly; do not guess record contents.
"""
MAX_HISTORY = 12
MAX_MESSAGE_CHARS = 4000


def proposal_tool(how_to_apply: str) -> Tool:
    """The one 'action' the assistant has: draft a change for a human. It changes nothing."""

    def handler(args: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "proposed_not_applied",
            "requires_human_approval": True,
            "summary": args["summary"],
            "target": args.get("target", ""),
            "steps": list(args.get("steps", [])),
            "how_to_apply": how_to_apply,
        }

    return Tool(
        name="propose_change",
        description=(
            "Draft a change for a human to review. Nothing is applied, stored or sent; the human applies it "
            "through the application's normal workflow."
        ),
        handler=handler,
        parameters={
            "type": "object",
            "properties": {
                "summary": {"type": "string", "maxLength": 1000},
                "target": {"type": "string", "maxLength": 200},
                "steps": {"type": "array", "items": {"type": "string", "maxLength": 500}, "maxItems": 20},
            },
            "required": ["summary"],
            "additionalProperties": False,
        },
    )


def openai_tool_specs(tools: Sequence[Tool]) -> list[dict[str, Any]]:
    return [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.schema()}}
        for t in tools
    ]


@dataclass
class ChatResult:
    reply: str
    tools_used: list[str] = field(default_factory=list)
    proposals: list[dict[str, Any]] = field(default_factory=list)
    advisory: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "reply": self.reply,
            "tools_used": self.tools_used,
            "proposals": self.proposals,
            "advisory": self.advisory,
            "notice": "Advisory only. Nothing was changed; proposals must be applied by a human.",
        }


def _clean_history(history: Any, redactor: Redactor) -> list[dict[str, str]]:
    if not isinstance(history, list):
        return []
    clean: list[dict[str, str]] = []
    for item in history[-MAX_HISTORY:]:
        if not isinstance(item, Mapping):
            continue
        role, content = item.get("role"), item.get("content")
        if role in ("user", "assistant") and isinstance(content, str):
            clean.append({"role": role, "content": redactor.text(content[:MAX_MESSAGE_CHARS])})
    return clean


def _parse_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise ToolError("tool arguments were not valid JSON") from exc
    if not isinstance(parsed, dict):
        raise ToolError("tool arguments must be a JSON object")
    return parsed


class Assistant:
    def __init__(
        self, registry: ToolRegistry, backend: ChatBackend | None, system_prompt: str, max_steps: int = 6
    ) -> None:
        self.registry = registry
        self.backend = backend
        self.system_prompt = CORE_RULES + "\n" + system_prompt
        self.max_steps = max_steps

    @property
    def enabled(self) -> bool:
        return self.backend is not None

    def _run_tool_call(self, principal: Principal, call: Mapping[str, Any], result: ChatResult) -> dict[str, Any]:
        raw_function = call.get("function")
        function: Mapping[str, Any] = raw_function if isinstance(raw_function, Mapping) else {}
        name = str(function.get("name", ""))
        try:
            output = self.registry.call(principal, name, _parse_arguments(function.get("arguments")))
            result.tools_used.append(name)
            if name == "propose_change" and isinstance(output, dict):
                result.proposals.append(output)
            content = json.dumps(output, sort_keys=True)
        except ToolError as exc:
            content = json.dumps({"error": str(exc)})
        return {"role": "tool", "tool_call_id": str(call.get("id", "")), "content": content}

    def chat(self, principal: Principal, message: str, history: Any = None) -> ChatResult:
        if self.backend is None:
            raise BackendDisabledError("no model backend configured (set REPO_AI_BASE_URL and REPO_AI_MODEL)")
        if not isinstance(message, str) or not message.strip():
            raise ToolError("message must be a non-empty string")
        redactor = self.registry.redactor
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            *_clean_history(history, redactor),
            {"role": "user", "content": redactor.text(message[:MAX_MESSAGE_CHARS])},
        ]
        specs = openai_tool_specs(self.registry.available(principal))
        result = ChatResult(reply="")
        for _ in range(self.max_steps):
            reply = self.backend.complete(messages, specs)
            calls = reply.get("tool_calls") or []
            if not isinstance(calls, list) or not calls:
                result.reply = redactor.text(str(reply.get("content") or ""))
                return result
            messages.append({"role": "assistant", "content": reply.get("content") or "", "tool_calls": calls})
            messages.extend(self._run_tool_call(principal, c, result) for c in calls if isinstance(c, Mapping))
        raise BackendError("the assistant did not finish within the tool-call limit")
