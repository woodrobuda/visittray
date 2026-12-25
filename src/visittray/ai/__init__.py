# Copyright 2026 Roy Woods
"""Read-only, advisory AI access layer: MCP server + web chat over shared read-only tools.

The generic modules in this package are vendored from repo_ai_assistant 0.1.0 and are identical across
repositories; ``adapter.py`` is the only application-specific module. See docs/AI_ACCESS.md.

AI access is OFF unless ``REPO_AI_ENABLED=1``; ``REPO_AI_DISABLED=1`` always wins (see ``killswitch.py``).
Importing this package imports nothing else, so the application never depends on the AI layer.
"""
