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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "ui":
            serve_ui(create_ui(Visittray(args.database)), args, "Visittray")
            return 0
        run_common(args, Visittray(args.database), Handler, "Visittray")
    except (BadRequest, LookupError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
