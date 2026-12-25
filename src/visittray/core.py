"""Shared hardened HTTP/SQLite service core.

This module is intentionally identical across the clinquiry, aliastry,
casendex and visittray repositories (see docs/DEVELOPER_SPEC.md).
It fixes the defects the four generated ports had in common:

* SQLite connections are always closed (context manager commits/rolls back/closes).
* Request bodies are size-capped, must be JSON objects, and sockets time out.
* Callers authenticate with per-actor bearer tokens (stored as SHA-256 digests);
  the audit actor comes from the token, never from a client-supplied header.
* Every route declares a minimum role (read < write < admin).
* Input errors return 400, unknown objects 404, role failures 403, conflicts 409,
  and unexpected errors a generic 500 without internal detail.
* Access logs never contain query strings or bodies.
* Non-loopback binding requires TLS (or an explicit trusted-TLS-proxy flag).
* Audit details are scrubbed of sensitive keys as defence in depth.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import secrets
import sqlite3
import ssl
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

CORE_VERSION = "1.0.0"
MAX_BODY_BYTES = 1_048_576
REQUEST_TIMEOUT_SECONDS = 15
ROLES = ("read", "write", "admin")
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
ACTOR_RE = re.compile(r"^[A-Za-z0-9._@-]{1,64}$")
SENSITIVE_KEYS = frozenset({"ssn", "password", "password_hash", "token", "secret", "api_key"})

log = logging.getLogger("service.access")


class BadRequest(ValueError):
    """Client supplied invalid input (HTTP 400)."""


class NotFound(LookupError):
    """Requested object does not exist or is not visible to the caller (HTTP 404)."""


class Forbidden(PermissionError):
    """Caller's role does not allow the operation (HTTP 403)."""


class PayloadTooLarge(Exception):
    """Request body exceeds MAX_BODY_BYTES (HTTP 413)."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_bool(value: Any, field: str = "value") -> bool:
    """Strict boolean parsing: bool('false') is True, so never use bool() on input."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes", "on"}:
            return True
        if lowered in {"false", "0", "no", "off"}:
            return False
    raise BadRequest(f"{field} must be a boolean")


def parse_int(value: Any, field: str, minimum: int | None = None, maximum: int | None = None) -> int:
    if isinstance(value, bool) or value is None:
        raise BadRequest(f"{field} must be an integer")
    try:
        number = int(str(value).strip()) if isinstance(value, str) else int(value)
    except (TypeError, ValueError) as exc:
        raise BadRequest(f"{field} must be an integer") from exc
    if isinstance(value, float) and value != number:
        raise BadRequest(f"{field} must be an integer")
    if minimum is not None and number < minimum:
        raise BadRequest(f"{field} must be >= {minimum}")
    if maximum is not None and number > maximum:
        raise BadRequest(f"{field} must be <= {maximum}")
    return number


def parse_text(value: Any, field: str, max_length: int = 2000, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str | int | float) or isinstance(value, bool):
        raise BadRequest(f"{field} must be text")
    text = str(value).strip()
    if required and not text:
        raise BadRequest(f"{field} is required")
    if len(text) > max_length:
        raise BadRequest(f"{field} exceeds {max_length} characters")
    if any(ord(ch) < 32 and ch not in "\t\n\r" for ch in text):
        raise BadRequest(f"{field} contains control characters")
    return text


def scrub(details: dict[str, Any] | None) -> dict[str, Any]:
    """Remove sensitive keys (recursively) before anything is written to the audit log."""
    if not details:
        return {}
    clean: dict[str, Any] = {}
    for key, value in details.items():
        if key.lower() in SENSITIVE_KEYS:
            continue
        clean[key] = scrub(value) if isinstance(value, dict) else value
    return clean


@dataclass(frozen=True)
class Principal:
    actor: str
    role: str
    token_id: int

    def has(self, role: str) -> bool:
        return ROLES.index(self.role) >= ROLES.index(role)

    def require(self, role: str) -> None:
        if not self.has(role):
            raise Forbidden(f"role '{role}' required")


CORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS api_tokens (
    token_id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('read','write','admin')),
    token_sha256 TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT,
    details TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_audit_entity ON audit_log(entity_type, entity_id);
"""


class SQLiteStore:
    """Base class: connection management, API tokens and the audit log."""

    schema: str = ""

    def __init__(self, database: str | Path) -> None:
        self.database = str(database)
        with self.connect() as db:
            db.executescript(CORE_SCHEMA + self.schema)
            self.migrate(db)

    def migrate(self, db: sqlite3.Connection) -> None:  # pragma: no cover - hook
        """Override to apply schema migrations after the base schema exists."""

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.database, timeout=20)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    # -- audit -----------------------------------------------------------------
    @staticmethod
    def audit(db: sqlite3.Connection, actor: str, action: str, entity_type: str,
              entity_id: Any = None, details: dict[str, Any] | None = None) -> None:
        db.execute(
            "INSERT INTO audit_log(actor,action,entity_type,entity_id,details,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (actor, action, entity_type, None if entity_id is None else str(entity_id),
             json.dumps(scrub(details), sort_keys=True, default=str), utc_now()),
        )

    def audit_events(self, entity_type: str | None = None, entity_id: Any = None,
                     limit: int = 100) -> list[dict[str, Any]]:
        limit = parse_int(limit, "limit", 1, 1000)
        sql = "SELECT * FROM audit_log"
        args: list[Any] = []
        if entity_type is not None:
            sql += " WHERE entity_type=?"
            args.append(entity_type)
            if entity_id is not None:
                sql += " AND entity_id=?"
                args.append(str(entity_id))
        sql += " ORDER BY event_id DESC LIMIT ?"
        args.append(limit)
        with self.connect() as db:
            rows = [dict(r) for r in db.execute(sql, args)]
        for row in rows:
            row["details"] = json.loads(row["details"])
        return rows

    # -- tokens ----------------------------------------------------------------
    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def create_token(self, actor: str, role: str) -> str:
        """Create a bearer token. The plaintext is returned once and never stored."""
        if not ACTOR_RE.fullmatch(actor or ""):
            raise BadRequest("actor must be 1-64 characters of A-Z a-z 0-9 . _ @ -")
        if role not in ROLES:
            raise BadRequest(f"role must be one of {', '.join(ROLES)}")
        token = secrets.token_urlsafe(32)
        with self.connect() as db:
            cur = db.execute(
                "INSERT INTO api_tokens(actor,role,token_sha256,created_at) VALUES(?,?,?,?)",
                (actor, role, self._digest(token), utc_now()))
            self.audit(db, "cli", "create_token", "api_token", cur.lastrowid,
                       {"actor": actor, "role": role})
        return token

    def revoke_token(self, token_id: int) -> None:
        with self.connect() as db:
            cur = db.execute("UPDATE api_tokens SET revoked_at=? WHERE token_id=? AND revoked_at IS NULL",
                             (utc_now(), token_id))
            if not cur.rowcount:
                raise NotFound(f"no active token {token_id}")
            self.audit(db, "cli", "revoke_token", "api_token", token_id)

    def list_tokens(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT token_id,actor,role,created_at,revoked_at FROM api_tokens ORDER BY token_id")]

    def authenticate(self, token: str) -> Principal | None:
        if not token or len(token) > 256:
            return None
        with self.connect() as db:
            row = db.execute(
                "SELECT token_id,actor,role FROM api_tokens WHERE token_sha256=? AND revoked_at IS NULL",
                (self._digest(token),)).fetchone()
        return None if row is None else Principal(row["actor"], row["role"], row["token_id"])


RouteFunc = Callable[[Any, Principal, dict[str, str], dict[str, str], dict[str, Any]], tuple[int, Any]]


@dataclass(frozen=True)
class Route:
    method: str
    pattern: re.Pattern[str]
    role: str
    func: RouteFunc


def route(method: str, pattern: str, role: str, func: RouteFunc) -> Route:
    return Route(method, re.compile(pattern), role, func)


class JSONHandler(BaseHTTPRequestHandler):
    """Routing, authentication, body limits, error mapping and safe logging."""

    service: SQLiteStore
    routes: tuple[Route, ...] = ()
    tls_enabled: bool = False
    timeout = REQUEST_TIMEOUT_SECONDS
    server_version = "service"
    sys_version = ""

    def _send(self, status: int, body: Any, extra: dict[str, str] | None = None) -> None:
        raw = b"" if status == 204 else json.dumps(body, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        if self.tls_enabled:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if raw:
            self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        header = self.headers.get("Content-Length")
        if header is None:
            return {}
        try:
            length = int(header)
        except ValueError as exc:
            raise BadRequest("invalid Content-Length") from exc
        if length < 0:
            raise BadRequest("invalid Content-Length")
        if length > MAX_BODY_BYTES:
            raise PayloadTooLarge()
        if length == 0:
            return {}
        try:
            data = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise BadRequest("body must be valid JSON") from exc
        if not isinstance(data, dict):
            raise BadRequest("body must be a JSON object")
        return data

    def _principal(self) -> Principal | None:
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return None
        return self.service.authenticate(header[7:].strip())

    def _dispatch(self, method: str) -> None:
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            if method == "GET" and path == "/health":
                return self._send(200, {"status": "ok"})
            candidates = [r for r in self.routes if r.pattern.fullmatch(path)]
            if not candidates:
                return self._send(404, {"error": "route not found"})
            matched = next((r for r in candidates if r.method == method), None)
            if matched is None:
                return self._send(405, {"error": "method not allowed"},
                                  {"Allow": ", ".join(sorted({r.method for r in candidates}))})
            principal = self._principal()
            if principal is None:
                return self._send(401, {"error": "unauthorized"}, {"WWW-Authenticate": "Bearer"})
            principal.require(matched.role)
            match = matched.pattern.fullmatch(path)
            params = match.groupdict() if match else {}
            raw_query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=50)
            query = {k: v[-1] for k, v in raw_query.items()}
            body = self._read_json() if method == "POST" else {}
            status, result = matched.func(self.service, principal, params, query, body)
            return self._send(status, result)
        except PayloadTooLarge:
            return self._send(413, {"error": "request body too large"})
        except Forbidden as exc:
            return self._send(403, {"error": str(exc) or "forbidden"})
        except NotFound as exc:
            return self._send(404, {"error": exc.args[0] if exc.args else "not found"})
        except sqlite3.IntegrityError:
            return self._send(409, {"error": "conflict with existing data"})
        except (BadRequest, ValueError, TypeError, KeyError) as exc:
            message = str(exc) if isinstance(exc, BadRequest) else "invalid request"
            if isinstance(exc, KeyError):
                message = f"missing field {exc.args[0]!r}" if exc.args else "missing field"
            return self._send(400, {"error": message})
        except Exception:  # noqa: BLE001 - last-resort guard; detail goes to server log only
            logging.getLogger("service.error").exception("unhandled error on %s %s", method,
                                                         urlparse(self.path).path)
            return self._send(500, {"error": "internal server error"})

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._send(405, {"error": "method not allowed"})

    do_DELETE = do_PUT  # noqa: N815
    do_PATCH = do_PUT  # noqa: N815

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        # Never log query strings or bodies: they can carry identifiers.
        log.info("%s %s %s", self.command, urlparse(self.path).path, code)

    def log_message(self, fmt: str, *args: Any) -> None:
        log.info("%s", fmt % args if args else fmt)


def make_handler(base: type[JSONHandler], service: SQLiteStore) -> type[JSONHandler]:
    return type(base.__name__ + "Bound", (base,), {"service": service})


def build_server(handler: type[JSONHandler], host: str, port: int, tls_cert: str | None = None,
                 tls_key: str | None = None, behind_tls_proxy: bool = False) -> ThreadingHTTPServer:
    """Create the HTTP(S) server. Non-loopback plain HTTP is refused unless the operator
    states a trusted TLS-terminating proxy is in front (behind_tls_proxy)."""
    if bool(tls_cert) != bool(tls_key):
        raise BadRequest("--tls-cert and --tls-key must be given together")
    if host not in LOOPBACK_HOSTS and not tls_cert and not behind_tls_proxy:
        raise BadRequest("binding beyond loopback requires --tls-cert/--tls-key or --behind-tls-proxy")
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    if tls_cert and tls_key:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(tls_cert, tls_key)
        server.socket = context.wrap_socket(server.socket, server_side=True,
                                            do_handshake_on_connect=False)
        handler.tls_enabled = True
    return server


def add_common_arguments(sub: argparse._SubParsersAction, default_port: int) -> None:
    serve = sub.add_parser("serve", help="run the JSON API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=default_port)
    serve.add_argument("--tls-cert")
    serve.add_argument("--tls-key")
    serve.add_argument("--behind-tls-proxy", action="store_true",
                       help="allow plain HTTP on a non-loopback interface behind a trusted TLS proxy")
    token = sub.add_parser("create-token", help="create a bearer token (printed once)")
    token.add_argument("--actor", required=True)
    token.add_argument("--role", choices=ROLES, default="read")
    revoke = sub.add_parser("revoke-token", help="revoke a bearer token by id")
    revoke.add_argument("token_id", type=int)
    sub.add_parser("list-tokens", help="list tokens (digests are never shown)")


def run_common(args: argparse.Namespace, service: SQLiteStore, handler: type[JSONHandler],
               label: str) -> bool:
    """Handle the shared sub-commands. Returns True when the command was handled."""
    if args.command == "create-token":
        print(service.create_token(args.actor, args.role))
        return True
    if args.command == "revoke-token":
        service.revoke_token(args.token_id)
        print(f"revoked token {args.token_id}")
        return True
    if args.command == "list-tokens":
        print(json.dumps(service.list_tokens(), indent=2))
        return True
    if args.command == "serve":
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
        server = build_server(make_handler(handler, service), args.host, args.port,
                              args.tls_cert, args.tls_key, args.behind_tls_proxy)
        scheme = "https" if args.tls_cert else "http"
        print(f"{label} listening on {scheme}://{args.host}:{args.port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return True
    return False
