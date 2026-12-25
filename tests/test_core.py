import sqlite3

import pytest

from visittray.core import (
    BadRequest,
    SQLiteStore,
    build_server,
    parse_bool,
    parse_int,
    parse_text,
    scrub,
)


@pytest.mark.parametrize("value,expected", [(True, True), (False, False), ("true", True), ("false", False),
                                            ("0", False), ("1", True), (0, False), (1, True), ("No", False)])
def test_parse_bool_strict(value, expected):
    assert parse_bool(value) is expected


@pytest.mark.parametrize("value", ["", "maybe", 2, None, [], "falsey"])
def test_parse_bool_rejects(value):
    with pytest.raises(BadRequest):
        parse_bool(value)


def test_parse_int_bounds():
    assert parse_int("5", "x", 1, 10) == 5
    for bad in ("0", "11", "abc", True, None, 1.5):
        with pytest.raises(BadRequest):
            parse_int(bad, "x", 1, 10)


def test_parse_text_controls_and_length():
    assert parse_text("  ok ", "f") == "ok"
    with pytest.raises(BadRequest):
        parse_text("a\x00b", "f")
    with pytest.raises(BadRequest):
        parse_text("x" * 11, "f", 10)
    with pytest.raises(BadRequest):
        parse_text("", "f", required=True)


def test_scrub_removes_sensitive_keys_recursively():
    assert scrub({"ssn": "x", "a": 1, "nested": {"password": "p", "b": 2}}) == {"a": 1, "nested": {"b": 2}}


def test_connections_are_closed(tmp_path, monkeypatch):
    opened, closed = [], []
    real = sqlite3.connect

    class Tracked(sqlite3.Connection):
        def close(self):
            closed.append(self)
            super().close()

    def fake(*a, **k):
        conn = real(*a, factory=Tracked, **k)
        opened.append(conn)
        return conn

    monkeypatch.setattr(sqlite3, "connect", fake)
    store = SQLiteStore(tmp_path / "c.sqlite3")
    store.create_token("someone", "read")
    with pytest.raises(RuntimeError), store.connect():
        raise RuntimeError("boom")
    assert opened and len(opened) == len(closed)


def test_tokens_hashed_and_revocable(tmp_path):
    store = SQLiteStore(tmp_path / "t.sqlite3")
    token = store.create_token("alice", "write")
    with store.connect() as db:
        stored = [r[0] for r in db.execute("SELECT token_sha256 FROM api_tokens")]
    assert token not in stored
    principal = store.authenticate(token)
    assert principal.actor == "alice" and principal.has("read") and not principal.has("admin")
    store.revoke_token(principal.token_id)
    assert store.authenticate(token) is None
    with pytest.raises(BadRequest):
        store.create_token("bad actor!", "read")


def test_non_loopback_requires_tls():
    from visittray.core import JSONHandler
    with pytest.raises(BadRequest):
        build_server(JSONHandler, "0.0.0.0", 0)  # noqa: S104 - asserting refusal
    with pytest.raises(BadRequest):
        build_server(JSONHandler, "127.0.0.1", 0, tls_cert="only-cert.pem")
