"""Fixtures. All data is synthetic and generated in-test."""
from __future__ import annotations

import http.client
import importlib.util
import json
import threading

import pytest

from visittray.api import Handler
from visittray.core import build_server, make_handler
from visittray.service import Visittray

# The AI layer is optional. Without the 'ai' dependencies (the MCP SDK), only the SDK-based AI tests are
# skipped; the application tests and tests/test_ai_kill_switch.py still run.
collect_ignore = [] if importlib.util.find_spec("mcp") else ["test_ai_core.py", "test_ai_adapter.py"]


@pytest.fixture()
def pc(tmp_path):
    return Visittray(tmp_path / "pc.sqlite3")


class Client:
    def __init__(self, port: int):
        self.port = port

    def call(self, method, path, body=None, token=None, raw=None, headers=None):
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            hdrs = dict(headers or {})
            if token:
                hdrs["Authorization"] = "Bearer " + token
            if data is not None:
                hdrs["Content-Type"] = "application/json"
            try:
                conn.request(method, path, body=data, headers=hdrs)
                response = conn.getresponse()
            except (BrokenPipeError, ConnectionResetError):
                return None, None, {}
            payload = response.read()
            return response.status, (json.loads(payload) if payload else None), dict(response.headers)
        finally:
            conn.close()


@pytest.fixture()
def api(pc):
    server = build_server(make_handler(Handler, pc), "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = Client(server.server_address[1])
    client.tokens = {role: pc.create_token(f"{role}-user", role) for role in ("read", "write", "admin")}
    yield client
    server.shutdown()
    server.server_close()
