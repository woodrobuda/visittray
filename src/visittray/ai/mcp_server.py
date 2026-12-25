# Copyright 2026 Roy Woods
# Vendored from repo_ai_assistant 0.1.0 (shared AI access core). Keep identical across repositories.
"""MCP server (official ``mcp`` Python SDK) exposing the read-only tools over stdio or streamable HTTP."""

from __future__ import annotations

import json
from typing import Any

import anyio
import mcp_types as types
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from pydantic import AnyHttpUrl
from starlette.applications import Starlette

from .killswitch import AIDisabledError
from .runtime import Runtime
from .security import hash_token
from .tools import Principal, ToolError

READ_ONLY = types.ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


class TokenStoreVerifier:
    """Adapts the AI token store to the SDK's bearer-token verifier protocol."""

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime

    async def verify_token(self, token: str) -> AccessToken | None:
        principal = self.runtime.tokens.authenticate(token, "mcp")
        if principal is None:
            return None
        return AccessToken(token=hash_token(token), client_id=principal.id, scopes=[principal.role])


def current_principal(runtime: Runtime, default: Principal | None) -> Principal:
    token = get_access_token()
    if token is not None:
        role = token.scopes[0] if token.scopes else "viewer"
        return Principal(token.client_id, role, "mcp")
    if default is None:
        raise ToolError("authentication required")
    return default


def build_server(runtime: Runtime, default_principal: Principal | None) -> Server[Any]:
    if not runtime.ai_enabled:
        raise AIDisabledError()  # kill switch: no server object, no tools registered
    spec = runtime.spec

    async def list_tools(
        _ctx: ServerRequestContext[Any], _params: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        principal = current_principal(runtime, default_principal)
        return types.ListToolsResult(
            tools=[
                types.Tool(name=t.name, description=t.description, input_schema=t.schema(), annotations=READ_ONLY)
                for t in runtime.registry.available(principal)
            ]
        )

    async def call_tool(_ctx: ServerRequestContext[Any], params: types.CallToolRequestParams) -> types.CallToolResult:
        try:
            principal = current_principal(runtime, default_principal)
            result = await anyio.to_thread.run_sync(
                runtime.registry.call, principal, params.name, dict(params.arguments or {})
            )
        except ToolError as exc:
            return types.CallToolResult(content=[types.TextContent(text=str(exc))], is_error=True)
        text = json.dumps(result, sort_keys=True)
        return types.CallToolResult(content=[types.TextContent(text=text)])

    return Server(
        f"{spec.app_name}-ai",
        version="0.1.0",
        instructions=(
            f"Read-only, advisory tools for {spec.app_name} (synthetic data, research use only). "
            "Nothing can be changed through this server; use propose_change to draft a change for a human."
        ),
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )


async def run_stdio(runtime: Runtime) -> None:
    server = build_server(runtime, runtime.stdio_principal())
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def build_http_app(runtime: Runtime, host: str, port: int) -> Starlette:
    """Streamable-HTTP MCP app. Every request needs a bearer token from REPO_AI_TOKENS."""
    if not runtime.tokens.configured:
        raise ValueError("REPO_AI_TOKENS must be set before serving MCP over HTTP")
    server = build_server(runtime, None)
    base = f"http://{host}:{port}"
    auth = AuthSettings(
        issuer_url=AnyHttpUrl(base),
        resource_server_url=AnyHttpUrl(f"{base}/mcp"),
        validate_token_resource=False,
    )
    return server.streamable_http_app(
        host=host,
        auth=auth,
        token_verifier=TokenStoreVerifier(runtime),
        stateless_http=True,
        json_response=True,
        max_request_body_size=64_000,
    )
