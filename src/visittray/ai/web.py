# Copyright 2026 Roy Woods
# Vendored from repo_ai_assistant 0.1.0 (shared AI access core). Keep identical across repositories.
"""Small web chat UI (Starlette) over the same read-only tool layer as the MCP server.

Security model: bearer-token auth on every API call, loopback bind by default, trusted-host check
(DNS-rebinding defence), per-principal and per-client rate limits, request-size cap, strict CSP with no
inline script, no CORS, JSON-only API. Rendering uses ``textContent`` only, so model output cannot inject HTML.
"""

from __future__ import annotations

import json
from typing import Any

import anyio
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .backend import BackendDisabledError, BackendError
from .killswitch import AIDisabledError
from .runtime import Runtime
from .security import bearer, is_loopback
from .tools import Principal, ToolDeniedError, ToolError

MAX_BODY = 32_000
SECURITY_HEADERS = {
    "content-security-policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'none'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "cache-control": "no-store",
    "cross-origin-opener-policy": "same-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title} AI assistant</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="/static/chat.css"></head>
<body><header><h1>{title} AI assistant</h1>
<p class="banner">Read-only and advisory. Synthetic data, research use only, not for clinical use.
Nothing is changed from here; proposals must be applied by a person through the normal workflow.</p></header>
<section id="auth"><label for="token">Access token</label>
<input id="token" type="password" autocomplete="off" placeholder="Bearer token from your operator">
<button id="save">Use token</button></section>
<main id="log" aria-live="polite"></main>
<form id="form"><textarea id="msg" rows="3" maxlength="4000" placeholder="Ask about the data or the code"></textarea>
<button type="submit">Send</button></form>
<script src="/static/chat.js"></script></body></html>
"""

SCRIPT = """'use strict';
const log = document.getElementById('log');
const history = [];
function token() { return sessionStorage.getItem('ai-token') || ''; }
function add(kind, text) {
  const div = document.createElement('div');
  div.className = 'msg ' + kind;
  div.textContent = text;
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
}
document.getElementById('save').addEventListener('click', () => {
  const field = document.getElementById('token');
  sessionStorage.setItem('ai-token', field.value.trim());
  field.value = '';
  add('system', 'Token stored for this browser tab only.');
});
document.getElementById('form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const box = document.getElementById('msg');
  const message = box.value.trim();
  if (!message) { return; }
  box.value = '';
  add('user', message);
  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token()},
      body: JSON.stringify({message: message, history: history.slice(-12)})
    });
    const data = await res.json();
    if (!res.ok) { add('error', data.error || ('HTTP ' + res.status)); return; }
    history.push({role: 'user', content: message}, {role: 'assistant', content: data.reply});
    add('assistant', data.reply || '(no reply)');
    if (data.tools_used && data.tools_used.length) { add('meta', 'Tools used: ' + data.tools_used.join(', ')); }
    for (const p of data.proposals || []) {
      add('proposal', 'PROPOSAL (not applied, needs human approval): ' + p.summary +
          (p.steps && p.steps.length ? '\\n- ' + p.steps.join('\\n- ') : '') + '\\nHow to apply: ' + p.how_to_apply);
    }
  } catch (err) { add('error', 'Request failed'); }
});
"""

STYLE = """body{font-family:system-ui,sans-serif;max-width:56rem;margin:0 auto;padding:1rem;color:#1b1b1b}
.banner{background:#fff4ce;border:1px solid #e0c060;padding:.5rem;border-radius:4px}
#log{border:1px solid #ccc;min-height:20rem;max-height:60vh;overflow:auto;padding:.5rem;margin:1rem 0}
.msg{white-space:pre-wrap;margin:.4rem 0;padding:.4rem;border-radius:4px}
.user{background:#e8f0fe}.assistant{background:#f4f4f4}.proposal{background:#fdecea;border:1px dashed #c00}
.meta,.system{color:#555;font-size:.85rem}.error{color:#a00}
textarea{width:100%}
"""


class BodyLimitMiddleware:
    """Rejects request bodies larger than ``MAX_BODY`` bytes before they are buffered."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        try:
            declared = int(headers.get(b"content-length", b"0"))
        except ValueError:
            declared = MAX_BODY + 1
        if declared > MAX_BODY:
            await JSONResponse({"error": "request too large"}, status_code=413)(scope, receive, send)
            return
        received = 0

        async def limited() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAX_BODY:
                raise ToolError("request too large")
            return message

        await self.app(scope, limited, send)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend((k.encode(), v.encode()) for k, v in SECURITY_HEADERS.items())
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, with_headers)


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


class ChatWebApp:
    """Request handlers for the web chat; one instance per runtime."""

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self.title = runtime.spec.app_name

    def authenticate(self, request: Request) -> Principal | JSONResponse:
        client = f"ip:{request.client.host if request.client else 'unknown'}"
        if not self.runtime.limiter.allow(client):
            return _error("rate limit exceeded", 429)
        principal = self.runtime.tokens.authenticate(bearer(request.headers.get("authorization")), "web")
        if principal is None:
            return _error("authentication required", 401)
        if not self.runtime.limiter.allow(f"principal:{principal.id}"):
            return _error("rate limit exceeded", 429)
        return principal

    @staticmethod
    async def read_json(request: Request) -> dict[str, Any] | JSONResponse:
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            return _error("content-type must be application/json", 415)
        try:
            body = json.loads(await request.body() or b"{}")
        except (ValueError, ToolError):
            return _error("invalid JSON body", 400)
        if not isinstance(body, dict):
            return _error("JSON body must be an object", 400)
        return body

    async def index(self, _request: Request) -> Response:
        return Response(PAGE.format(title=self.title), media_type="text/html; charset=utf-8")

    async def script(self, _request: Request) -> Response:
        return Response(SCRIPT, media_type="text/javascript; charset=utf-8")

    async def style(self, _request: Request) -> Response:
        return Response(STYLE, media_type="text/css; charset=utf-8")

    async def health(self, _request: Request) -> Response:
        return JSONResponse({"status": "ok", "backend_enabled": self.runtime.assistant.enabled})

    async def list_tools(self, request: Request) -> Response:
        principal = self.authenticate(request)
        if isinstance(principal, JSONResponse):
            return principal
        tools = [
            {"name": t.name, "description": t.description, "parameters": t.schema(), "min_role": t.min_role}
            for t in self.runtime.registry.available(principal)
        ]
        return JSONResponse({"principal": principal.id, "role": principal.role, "tools": tools})

    async def call_tool(self, request: Request) -> Response:
        principal = self.authenticate(request)
        if isinstance(principal, JSONResponse):
            return principal
        body = await self.read_json(request)
        if isinstance(body, JSONResponse):
            return body
        name = request.path_params["name"]
        try:
            result = await anyio.to_thread.run_sync(self.runtime.registry.call, principal, name, body)
        except ToolDeniedError as exc:
            return _error(str(exc), 403)
        except ToolError as exc:
            return _error(str(exc), 400)
        return JSONResponse({"result": result, "advisory": True})

    async def chat(self, request: Request) -> Response:
        principal = self.authenticate(request)
        if isinstance(principal, JSONResponse):
            return principal
        body = await self.read_json(request)
        if isinstance(body, JSONResponse):
            return body
        try:
            result = await anyio.to_thread.run_sync(
                self.runtime.assistant.chat, principal, body.get("message", ""), body.get("history")
            )
        except BackendDisabledError as exc:
            return _error(str(exc), 503)
        except BackendError as exc:
            return _error(str(exc), 502)
        except ToolError as exc:
            return _error(str(exc), 400)
        return JSONResponse(result.as_dict())


def create_app(runtime: Runtime, host: str = "127.0.0.1") -> Starlette:
    if not runtime.ai_enabled:
        raise AIDisabledError()  # kill switch: no app, so no chat or tool route exists
    if not runtime.tokens.configured:
        raise ValueError("REPO_AI_TOKENS must be set (see 'hash-token') before starting the web chat")
    handlers = ChatWebApp(runtime)
    allowed_hosts = ["127.0.0.1", "localhost", "[::1]"] if is_loopback(host) else ["*"]
    return Starlette(
        routes=[
            Route("/", handlers.index),
            Route("/static/chat.js", handlers.script),
            Route("/static/chat.css", handlers.style),
            Route("/healthz", handlers.health),
            Route("/api/tools", handlers.list_tools),
            Route("/api/tools/{name}", handlers.call_tool, methods=["POST"]),
            Route("/api/chat", handlers.chat, methods=["POST"]),
        ],
        middleware=[
            Middleware(SecurityHeadersMiddleware),
            Middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts),
            Middleware(BodyLimitMiddleware),
        ],
    )
