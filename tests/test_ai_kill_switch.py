# Copyright 2026 Roy Woods
"""The AI kill switch: AI access is off by default and REPO_AI_DISABLED=1 always wins.

Most of these tests need only the standard library, so they also run without the optional ``ai`` extra.
"""

from __future__ import annotations

import dataclasses
import http.client
import importlib.util
import json
import os
import pkgutil
import re
import socket
import subprocess
import sys
import textwrap
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

import visittray
from visittray.ai import cli
from visittray.ai.backend import (
    BackendConfig,
    BackendDisabledError,
    OpenAICompatibleBackend,
    backend_from_env,
)
from visittray.ai.killswitch import (
    DISABLE_VAR,
    ENABLE_VAR,
    EXIT_DISABLED,
    AIDisabledError,
    ai_enabled,
    require_enabled,
)
from visittray.ai.runtime import AdapterSpec, build_runtime
from visittray.ai.tools import Tool

PACKAGE = visittray.__name__
ON = {ENABLE_VAR: "1"}
CONFIGURED_BACKEND = {
    "REPO_AI_BASE_URL": "https://api.example.org/v1",
    "REPO_AI_MODEL": "configured-model",
    "REPO_AI_API_KEY": "sk-configured-not-real",
    "REPO_AI_ALLOW_REMOTE_BACKEND": "1",
}
OFF_ENVS = [
    {},
    {**CONFIGURED_BACKEND},
    {**CONFIGURED_BACKEND, ENABLE_VAR: "0"},
    {**CONFIGURED_BACKEND, ENABLE_VAR: "1", DISABLE_VAR: "1"},
    {**CONFIGURED_BACKEND, ENABLE_VAR: "true", DISABLE_VAR: "yes"},
    {**CONFIGURED_BACKEND, ENABLE_VAR: "1", DISABLE_VAR: "unexpected"},  # unknown value fails closed
    {**CONFIGURED_BACKEND, ENABLE_VAR: "enabled"},  # only explicit true values enable
]
SUBCOMMANDS = [
    ["mcp"],
    ["mcp", "--transport", "http"],
    ["web"],
    ["tools"],
    ["hash-token", "--principal", "someone"],
]


class CountingBackend:
    """A mocked model client: records every call it receives."""

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, messages: Sequence[Mapping[str, Any]], tools: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        self.calls += 1
        return {"role": "assistant", "content": "should never be reached"}


def spec() -> AdapterSpec:
    return AdapterSpec(
        app_name="kill-switch-test",
        tools=[Tool("echo_text", "Echo.", lambda a: {"echo": a.get("text", "")})],
        system_prompt="Test.",
        how_to_apply="n/a",
    )


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Fail loudly (and record) any attempt to open a connection."""
    attempts: list[str] = []

    def refuse(name: str) -> Any:
        def _refuse(*_args: Any, **_kwargs: Any) -> Any:
            attempts.append(name)
            raise AssertionError(f"outbound network attempt via {name}")

        return _refuse

    monkeypatch.setattr(http.client, "HTTPConnection", refuse("HTTPConnection"))
    monkeypatch.setattr(http.client, "HTTPSConnection", refuse("HTTPSConnection"))
    monkeypatch.setattr(socket, "create_connection", refuse("create_connection"))
    monkeypatch.setattr(socket.socket, "connect", refuse("socket.connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", refuse("socket.connect_ex"))
    return attempts


# -- the switch itself ----------------------------------------------------------------------------------------
def test_disabled_by_default_and_override_wins() -> None:
    assert not ai_enabled({})
    for value in ("1", "true", "YES", " on "):
        assert ai_enabled({ENABLE_VAR: value})
    for value in ("", "0", "false", "no", "off", "enabled", "2"):
        assert not ai_enabled({ENABLE_VAR: value})
    for value in ("1", "true", "yes", "on", "anything"):
        assert not ai_enabled({ENABLE_VAR: "1", DISABLE_VAR: value})
    for value in ("", "0", "false", "no", "off"):
        assert ai_enabled({ENABLE_VAR: "1", DISABLE_VAR: value})
    with pytest.raises(AIDisabledError, match="AI access is disabled"):
        require_enabled({})
    require_enabled(ON)


def test_reads_process_environment_when_no_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENABLE_VAR, raising=False)
    monkeypatch.delenv(DISABLE_VAR, raising=False)
    assert not ai_enabled()
    monkeypatch.setenv(ENABLE_VAR, "1")
    assert ai_enabled()
    monkeypatch.setenv(DISABLE_VAR, "1")
    assert not ai_enabled()


# -- kill switch beats a configured backend ------------------------------------------------------------------
@pytest.mark.parametrize("env", OFF_ENVS)
def test_kill_switch_beats_configured_backend(env: dict[str, str], no_network: list[str]) -> None:
    assert not ai_enabled(env)
    assert backend_from_env(env) is None
    config = BackendConfig.from_env(env)
    assert not config.enabled
    with pytest.raises(BackendDisabledError):
        OpenAICompatibleBackend(config)
    mocked = CountingBackend()
    with pytest.raises(AIDisabledError):
        build_runtime(spec(), env, backend=mocked)  # even an injected client is refused
    with pytest.raises(AIDisabledError):
        build_runtime(spec(), env, backend_factory=lambda _env: mocked)
    assert mocked.calls == 0
    assert no_network == []


def test_backend_client_refuses_to_send_when_disabled(no_network: list[str]) -> None:
    enabled = BackendConfig.from_env({**CONFIGURED_BACKEND, **ON})
    backend = OpenAICompatibleBackend(enabled)
    backend.config = dataclasses.replace(enabled, enabled=False)
    with pytest.raises(BackendDisabledError):
        backend.complete([{"role": "user", "content": "hi"}], [])
    assert no_network == []


def test_enabled_without_model_builds_no_client() -> None:
    assert backend_from_env(ON) is None
    runtime = build_runtime(spec(), ON)
    assert runtime.ai_enabled and not runtime.assistant.enabled


# -- the command line (MCP server and web chat entry point) ---------------------------------------------------
@pytest.mark.parametrize("argv", SUBCOMMANDS)
@pytest.mark.parametrize("env", OFF_ENVS)
def test_cli_refuses_everything_before_touching_anything(
    argv: list[str], env: dict[str, str], no_network: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    built: list[bool] = []

    def factory() -> Any:
        built.append(True)
        raise AssertionError("the adapter must not be built while AI is disabled")

    assert cli.main(factory, "demo-ai", argv, env=env) == EXIT_DISABLED
    assert built == []
    err = capsys.readouterr().err
    assert "AI access is disabled" in err and "sk-configured" not in err
    assert no_network == []


def test_cli_uses_process_environment(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv(ENABLE_VAR, "1")
    monkeypatch.setenv(DISABLE_VAR, "1")
    for key, value in CONFIGURED_BACKEND.items():
        monkeypatch.setenv(key, value)
    assert cli.main(lambda: build_runtime(spec()), "demo-ai", ["mcp"]) == EXIT_DISABLED
    assert "AI access is disabled" in capsys.readouterr().err


def test_cli_reports_adapter_refusal(capsys: pytest.CaptureFixture[str]) -> None:
    def factory() -> Any:
        raise AIDisabledError()

    assert cli.main(factory, "demo-ai", ["tools"], env=ON) == EXIT_DISABLED
    assert "AI access is disabled" in capsys.readouterr().err


def test_cli_reports_missing_ai_extra(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setitem(sys.modules, f"{PACKAGE}.ai.mcp_server", None)
    monkeypatch.setitem(sys.modules, f"{PACKAGE}.ai.web", None)
    if importlib.util.find_spec("uvicorn") is None:  # pragma: no cover - depends on the environment
        monkeypatch.setitem(sys.modules, "uvicorn", None)
    runtime = build_runtime(spec(), ON)
    for argv in (["mcp"], ["web"]):
        assert cli.main(lambda: runtime, "demo-ai", argv, env=ON) == 2
        assert "optional AI dependencies are missing" in capsys.readouterr().err


# -- MCP server and web chat refuse a disabled runtime -------------------------------------------------------
def test_mcp_server_and_web_chat_refuse_when_disabled(no_network: list[str]) -> None:
    pytest.importorskip("mcp")
    from visittray.ai.mcp_server import build_http_app, build_server
    from visittray.ai.web import create_app

    enabled = build_runtime(spec(), {**ON, "REPO_AI_TOKENS": "x:viewer:" + "0" * 64})
    disabled = dataclasses.replace(enabled, ai_enabled=False)  # e.g. a hand-built Runtime: fails closed
    with pytest.raises(AIDisabledError):
        build_server(disabled, None)  # no MCP server object, so no tools are registered
    with pytest.raises(AIDisabledError):
        build_http_app(disabled, "127.0.0.1", 8766)
    with pytest.raises(AIDisabledError):
        create_app(disabled)  # no web app, so /api/chat and /api/tools do not exist
    assert build_server(enabled, None) is not None
    assert no_network == []


# -- the application never depends on the AI layer -------------------------------------------------------------
def _package_dir() -> Path:
    return Path(visittray.__file__).resolve().parent


def test_application_code_never_imports_the_ai_layer() -> None:
    root = _package_dir()
    pattern = re.compile(
        rf"^\s*(from\s+({re.escape(PACKAGE)}\.ai|\.+ai)\b|from\s+({re.escape(PACKAGE)}|\.+)\s+import\s+.*\bai\b"
        rf"|import\s+{re.escape(PACKAGE)}\.ai\b)",
        re.MULTILINE,
    )
    offenders = [
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if "ai" not in path.relative_to(root).parts[:1] and pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


BLOCKER = textwrap.dedent(
    """
    import importlib, importlib.abc, json, pkgutil, sys

    class Block(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] in ("mcp", "mcp_types"):
                raise ModuleNotFoundError(f"blocked for test: {name}", name=name)
            return None

    sys.meta_path.insert(0, Block())
    package = importlib.import_module(sys.argv[1])
    needs_mcp = []
    for info in pkgutil.iter_modules(package.__path__):
        if info.name in ("ai", "__main__"):
            continue
        try:
            importlib.import_module(f"{sys.argv[1]}.{info.name}")
        except ImportError as exc:
            if (exc.name or "").split(".")[0] in ("mcp", "mcp_types"):
                needs_mcp.append(info.name)
        except Exception:  # noqa: BLE001 - unrelated configuration needs are out of scope here
            pass
    from importlib import import_module
    ai_main = import_module(f"{sys.argv[1]}.ai.__main__").main
    code = ai_main(["mcp"])
    print(json.dumps({"needs_mcp": needs_mcp, "exit": code, "mcp_loaded": "mcp" in sys.modules}))
    """
)


def test_application_and_disabled_cli_work_without_the_ai_extra() -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("REPO_AI_")}
    env.update(CONFIGURED_BACKEND)
    package_parent = str(_package_dir().parent)  # works for src/ layouts that are not installed (pytest pythonpath)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (package_parent, env.get("PYTHONPATH", "")) if p)
    proc = subprocess.run(  # noqa: S603 - fixed interpreter and inline script, no shell
        [sys.executable, "-c", BLOCKER, PACKAGE],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result == {"needs_mcp": [], "exit": EXIT_DISABLED, "mcp_loaded": False}
    assert "AI access is disabled" in proc.stderr


def test_ai_package_import_has_no_side_effects() -> None:
    names = {m.name for m in pkgutil.iter_modules([str(_package_dir() / "ai")])}
    assert "killswitch" in names
    source = (_package_dir() / "ai" / "__init__.py").read_text(encoding="utf-8")
    assert "import" not in source.split('"""')[-1]  # the package __init__ imports nothing
