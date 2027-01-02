"""Command-line entry point: ``visittray <command>``."""
from __future__ import annotations

import argparse
import os
import sys

from .api import Handler
from .core import BadRequest, add_common_arguments, run_common
from .service import Visittray
from .web import DEFAULT_UI_PORT, create_ui
from .webui import add_ui_arguments, serve_ui


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="visittray",
                                     description="Patient communication API (research use only)")
    parser.add_argument("--database",
                        default=os.environ.get("VISITTRAY_DATABASE", "visittray.sqlite3"))
    sub = parser.add_subparsers(dest="command", required=True)
    add_common_arguments(sub, 8082)
    ui_parser = sub.add_parser("ui", help="run the web UI (loopback by default; see docs/WEB_UI.md)")
    add_ui_arguments(ui_parser, DEFAULT_UI_PORT)
    enroll = sub.add_parser("create-enrollment", help="create a single-use patient enrollment code")
    enroll.add_argument("--person-id", type=int, required=True)
    enroll.add_argument("--ttl-hours", type=int, default=24)
    service = sub.add_parser("create-service-token", help="create a scoped integration token")
    service.add_argument("--actor", required=True)
    service.add_argument("--scopes", required=True, help="space-separated scopes")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        service = Visittray(args.database)
        if args.command == "ui":
            serve_ui(create_ui(service), args, "Visittray")
            return 0
        if args.command == "create-service-token":
            print(service.create_token(args.actor, "write", principal_type="service", scopes=args.scopes))
            return 0
        if args.command == "create-enrollment":
            import json
            print(json.dumps(service.create_enrollment(args.person_id, "cli", args.ttl_hours), indent=2))
            return 0
        run_common(args, service, Handler, "Visittray")
    except (BadRequest, LookupError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
