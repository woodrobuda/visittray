# Copyright 2026 Roy Woods
"""Cookie-keeping HTTP client for the server-rendered web UI tests (stdlib only)."""
from __future__ import annotations

import http.client
import re
import threading
from urllib.parse import urlencode

CSRF_RE = re.compile(r'name="csrf" value="([^"]+)"')


class UIClient:
    def __init__(self, server):
        self.server = server
        self.port = server.server_address[1]
        self.cookie = None
        self.last = ""

    def request(self, method, path, form=None, headers=None, raw=None, content_type=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            hdrs = {"Host": f"127.0.0.1:{self.port}"}
            if self.cookie:
                hdrs["Cookie"] = self.cookie
            body = raw
            if form is not None:
                body = urlencode(form).encode()
            if body is not None:
                hdrs["Content-Type"] = content_type or "application/x-www-form-urlencoded"
            hdrs.update(headers or {})
            conn.request(method, path, body=body, headers=hdrs)
            resp = conn.getresponse()
            text = resp.read().decode("utf-8", "replace")
            set_cookie = resp.getheader("Set-Cookie")
            if set_cookie:
                value = set_cookie.split(";", 1)[0]
                self.cookie = None if value.endswith("=") else value
            self.last = text
            return resp.status, text, dict(resp.getheaders())
        finally:
            conn.close()

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def csrf(self, path="/"):
        _, text, _ = self.get(path)
        match = CSRF_RE.search(text)
        assert match, "no CSRF token on page"
        return match.group(1)

    def post(self, path, form=None, csrf_from="/", **kw):
        form = dict(form or {})
        if "csrf" not in form:
            form["csrf"] = self.csrf(csrf_from)
        return self.request("POST", path, form=form, **kw)

    def login(self, token):
        status, _, headers = self.request("POST", "/login", form={"token": token})
        assert status == 303, status
        return headers


def start(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
