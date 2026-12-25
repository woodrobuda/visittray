# Copyright 2026 Roy Woods
# Vendored from repo_ai_assistant 0.1.0 (shared AI access core). Keep identical across repositories.
"""Command line for the AI layer: ``mcp``, ``web``, ``tools`` and ``hash-token``."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping, Sequence

from .backend import BackendError
from .killswitch import DISABLED_MESSAGE, EXIT_DISABLED, AIDisabledError, ai_enabled
from .runtime import Runtime
from .security import check_bind, hash_token, new_token
from .tools import ROLES

RuntimeFactory = Callable[[], Runtime]


def parser(prog: str) -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog=prog, description="Read-only, advisory AI access (MCP server + web chat).")
    sub = root.add_subparsers(dest="command", required=True)
    mcp = sub.add_parser("mcp", help="run the MCP server (stdio by default)")
    mcp.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    mcp.add_argument("--host", default="127.0.0.1")
    mcp.add_argument("--port", type=int, default=8766)
    mcp.add_argument("--allow-remote-bind", action="store_true")
    web = sub.add_parser("web", help="run the web chat UI")
    web.add_argument("--host", default="127.0.0.1")
    web.add_argument("--port", type=int, default=8765)
    web.add_argument("--allow-remote-bind", action="store_true")
    sub.add_parser("tools", help="list the read-only tools")
    tok = sub.add_parser("hash-token", help="generate a token and its REPO_AI_TOKENS entry")
    tok.add_argument("--principal", required=True)
    tok.add_argument("--role", choices=ROLES, default="viewer")
    return root


def _missing_extra(prog: str, exc: ImportError) -> int:
    print(f"{prog}: optional AI dependencies are missing ({exc.name}); see docs/AI_ACCESS.md", file=sys.stderr)
    return 2


def main(
    factory: RuntimeFactory, prog: str, argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None
) -> int:
    args = parser(prog).parse_args(argv)
    # Kill switch: checked before the adapter, database, MCP SDK, web server or model client is touched.
    if not ai_enabled(env):
        print(f"{prog}: {DISABLED_MESSAGE}", file=sys.stderr)
        return EXIT_DISABLED
    if args.command == "hash-token":
        token = new_token()
        print(f"token (give to the user once; it is not stored): {token}")
        print(f"REPO_AI_TOKENS entry: {args.principal}:{args.role}:{hash_token(token)}")
        return 0
    try:
        runtime = factory()
    except AIDisabledError as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        return EXIT_DISABLED
    except (ValueError, BackendError) as exc:  # configuration problems: report without a traceback
        print(f"{prog}: {exc}", file=sys.stderr)
        return 2
    if args.command == "tools":
        for tool in runtime.registry.available(runtime.stdio_principal({"REPO_AI_MCP_ROLE": "analyst"})):
            print(json.dumps({"name": tool.name, "min_role": tool.min_role, "description": tool.description}))
        return 0
    check_bind(args.host, args.allow_remote_bind)
    try:
        import uvicorn  # imported lazily: only the servers need it

        if args.command == "web":
            from .web import create_app
        else:
            from .mcp_server import build_http_app, run_stdio
    except ImportError as exc:
        return _missing_extra(prog, exc)

    if args.command == "web":
        uvicorn.run(create_app(runtime, args.host), host=args.host, port=args.port, log_level="warning")
        return 0
    if args.transport == "stdio":
        import anyio

        anyio.run(run_stdio, runtime)
        return 0
    uvicorn.run(build_http_app(runtime, args.host, args.port), host=args.host, port=args.port, log_level="warning")
    return 0
