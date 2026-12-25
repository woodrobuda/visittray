# Copyright 2026 Roy Woods
"""Entry point: ``python -m visittray.ai`` (subcommands: mcp, web, tools, hash-token)."""

from __future__ import annotations

from collections.abc import Sequence

from .adapter import build
from .cli import main as cli_main


def main(argv: Sequence[str] | None = None) -> int:
    return cli_main(build, "visittray-ai", argv)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
