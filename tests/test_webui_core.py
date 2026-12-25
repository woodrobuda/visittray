# Copyright 2026 Roy Woods
"""Tests for the shared stdlib web UI core (identical in every repository that vendors webui.py)."""
from __future__ import annotations

import importlib
import logging

import pytest

try:  # repositories with and without a tests/__init__.py
    from tests.ui_pkg import PKG
    from tests.uiclient import UIClient, start
except ImportError:  # pragma: no cover - depends on the repository layout
    from ui_pkg import PKG
    from uiclient import UIClient, start

ui = importlib.import_module(PKG + ".webui")

TOKENS = {"tok-read": ("reader", "read"), "tok-write": ("writer", "write"), "tok-admin": ("boss", "admin")}


def _app():
    def auth(token):
        found = TOKENS.get(token)
        return ui.UIUser(*found) if found else None

    def show(request):
        return "Echo", ui.render("<p id=\"v\">{v}</p>", v=request.query.get("v", ""))

    def act(request):
        reason = ui.require_confirmation(request.form)
        request.flash(f"done: {reason}")
        return ui.redirect("/echo")

    def boom(request):
        raise RuntimeError("secret-internal-detail")

    return ui.UIApp(title="Test <App>", authenticate=auth, pages=(
        ui.page("GET", r"/", "read", show, "home"),
        ui.page("GET", r"/echo", "read", show, "echo"),
        ui.page("POST", r"/act", "write", act, "act"),
        ui.page("GET", r"/admin", "admin", show, "admin"),
        ui.page("GET", r"/boom", "read", boom, "boom"),
    ), nav=(("/", "Home", "read"), ("/admin", "Admin", "admin")))


@pytest.fixture()
def client():
    server = start(ui.build_ui_server(_app(), "127.0.0.1", 0))
    yield UIClient(server)
    server.shutdown()
    server.server_close()


def test_render_escapes_by_default():
    out = ui.render("<p>{a}</p>", a="<script>alert(1)</script>\"'")
    assert "<script>" not in out and "&lt;script&gt;" in out and "&quot;" in out and "&#x27;" in out
    assert ui.render("<p>{a}</p>", a=ui.Markup("<b>x</b>")) == "<p><b>x</b></p>"
    with pytest.raises(KeyError):
        ui.render("{missing}")


def test_links_and_redirects_are_same_origin_only():
    for bad in ("https://evil.example/", "//evil.example/", "javascript:alert(1)"):
        with pytest.raises(ValueError):
            ui.link(bad, "x")
        with pytest.raises(ValueError):
            ui.redirect(bad)


def test_unauthenticated_requests_redirect_to_login(client):
    status, _, headers = client.get("/")
    assert status == 303 and headers["Location"] == "/login"
    status, text, _ = client.get("/login")
    assert status == 200 and 'name="token"' in text


def test_static_css_is_public_and_has_no_remote_assets(client):
    status, text, headers = client.get("/static/ui.css")
    assert status == 200 and headers["Content-Type"].startswith("text/css")
    assert "http://" not in text and "https://" not in text and "prefers-color-scheme:dark" in text


def test_bad_token_is_rejected_and_good_token_sets_hardened_cookie(client):
    status, text, _ = client.request("POST", "/login", form={"token": "nope"})
    assert status == 401 and "Sign-in failed" in text
    headers = client.login("tok-read")
    cookie = headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Path=/" in cookie
    status, text, _ = client.get("/")
    assert status == 200 and "reader" in text


def test_security_headers_present(client):
    client.login("tok-read")
    _, _, headers = client.get("/")
    csp = headers["Content-Security-Policy"]
    assert "default-src 'none'" in csp and "script-src" not in csp and "frame-ancestors 'none'" in csp
    assert headers["X-Frame-Options"] == "DENY" and headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Cache-Control"] == "no-store" and headers["Referrer-Policy"] == "no-referrer"


def test_reflected_input_is_escaped(client):
    client.login("tok-read")
    _, text, _ = client.get("/echo?v=%3Cscript%3Ealert(1)%3C/script%3E")
    assert "<script>alert(1)</script>" not in text and "&lt;script&gt;" in text
    assert "Test &lt;App&gt;" in text


def test_role_checks(client):
    client.login("tok-read")
    assert client.get("/admin")[0] == 403
    assert client.post("/act", {"confirm": "yes", "reason": "r"})[0] == 403
    assert "Admin" not in client.get("/")[1].split("<main")[0]


def test_csrf_required_and_cross_site_refused(client):
    client.login("tok-write")
    assert client.request("POST", "/act", form={"confirm": "yes", "reason": "r"})[0] == 403
    assert client.request("POST", "/act", form={"csrf": "forged", "confirm": "yes", "reason": "r"})[0] == 403
    token = client.csrf()
    status, _, _ = client.request("POST", "/act", form={"csrf": token, "confirm": "yes", "reason": "r"},
                                  headers={"Origin": "https://evil.example"})
    assert status == 403
    status, _, _ = client.request("POST", "/act", form={"csrf": token, "confirm": "yes", "reason": "r"},
                                  headers={"Sec-Fetch-Site": "cross-site"})
    assert status == 403
    status, _, _ = client.request("POST", "/act", form={"csrf": token, "confirm": "yes", "reason": "r"},
                                  headers={"Origin": "null"})
    assert status == 403
    status, _, _ = client.request("POST", "/act", form={"csrf": token, "confirm": "yes", "reason": "r"},
                                  headers={"Origin": "null", "Sec-Fetch-Site": "same-origin"})
    assert status == 303
    status, _, headers = client.request("POST", "/act", form={"csrf": token, "confirm": "yes", "reason": "ok"})
    assert status == 303 and headers["Location"] == "/echo"


def test_confirmation_and_reason_required(client):
    client.login("tok-write")
    assert client.post("/act", {"reason": "r"})[0] == 400
    assert client.post("/act", {"confirm": "yes", "reason": "  "})[0] == 400
    assert client.post("/act", {"confirm": "yes", "reason": "x" * 2001})[0] == 400


def test_host_header_allow_list(client):
    status, _, _ = client.get("/login", headers={"Host": "evil.example"})
    assert status == 400


def test_logout_requires_post_and_csrf_and_ends_session(client):
    client.login("tok-read")
    assert client.get("/logout")[0] == 405
    old_cookie = client.cookie
    assert client.request("POST", "/logout", form={"csrf": "bad"})[0] == 403
    status, _, headers = client.post("/logout")
    assert status == 303 and "Max-Age=0" in headers["Set-Cookie"]
    client.cookie = old_cookie  # replaying the old session id must not work
    assert client.get("/")[0] == 303


def test_session_id_rotates_on_login(client):
    client.login("tok-read")
    first = client.cookie
    client.login("tok-write")
    assert client.cookie != first
    second = client.cookie
    client.cookie = first
    assert client.get("/")[0] == 303
    client.cookie = second
    assert client.get("/")[0] == 200


def test_errors_are_generic_and_logs_hold_no_values(client, caplog):
    client.login("tok-read")
    with caplog.at_level(logging.INFO):
        status, text, _ = client.get("/boom")
        client.get("/echo?v=SENSITIVE-VALUE-123")
    assert status == 500 and "secret-internal-detail" not in text
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "SENSITIVE-VALUE-123" not in logged and "tok-read" not in logged
    assert client.cookie.split("=", 1)[1] not in logged


def test_body_limits_and_content_type(client):
    client.login("tok-write")
    token = client.csrf()
    assert client.request("POST", "/act", raw=b"x" * (ui.MAX_FORM_BYTES + 1))[0] == 413
    assert client.request("POST", "/act", raw=b'{"csrf":"%s"}' % token.encode(),
                          content_type="application/json")[0] == 415


def test_login_rate_limited(client):
    for _ in range(ui.LOGIN_ATTEMPTS_PER_MINUTE):
        client.request("POST", "/login", form={"token": "bad"})
    assert client.request("POST", "/login", form={"token": "tok-read"})[0] == 429


def test_session_idle_and_absolute_timeouts():
    now = [0.0]
    store = ui.SessionStore(idle=10, absolute=100, clock=lambda: now[0])
    session = store.create(ui.UIUser("a", "read"))
    now[0] = 5
    assert store.get(session.sid) is session
    now[0] = 16
    assert store.get(session.sid) is None
    session = store.create(ui.UIUser("a", "read"))
    for t in range(20, 130, 5):
        now[0] = t
        result = store.get(session.sid)
    assert result is None


def test_non_loopback_bind_requires_tls_and_allowed_host():
    with pytest.raises(ValueError):
        ui.build_ui_server(_app(), "0.0.0.0", 0)  # noqa: S104 - asserting the refusal
    with pytest.raises(ValueError):
        ui.build_ui_server(_app(), "0.0.0.0", 0, behind_tls_proxy=True)  # noqa: S104


def test_other_methods_refused(client):
    assert client.request("PUT", "/")[0] == 405
    assert client.request("DELETE", "/")[0] == 405
