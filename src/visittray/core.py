"""Shared hardened HTTP/SQLite service core.

This module began as a shared core across related repositories. Visittray now
diverges: see docs/DEVELOPER_SPEC.md and docs/ADR-001-narrow-hold-lift.md.
Other repositories keep their own copies; this change does not edit them.
It fixes the defects the four generated ports had in common:

* SQLite connections are always closed (context manager commits/rolls back/closes).
* Request bodies are size-capped, must be JSON objects, and sockets time out.
* Callers authenticate with per-actor bearer tokens (stored as SHA-256 digests);
  the audit actor comes from the token, never from a client-supplied header.
* Tokens expire. Access tokens are short-lived; refresh tokens rotate on use.
* Principals have a type (`staff`, `patient`, `service`) in addition to role.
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
import os
import re
import secrets
import sqlite3
import ssl
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

CORE_VERSION = "1.1.0"
MAX_BODY_BYTES = 1_048_576
REQUEST_TIMEOUT_SECONDS = 15
ROLES = ("read", "write", "admin")
PRINCIPAL_TYPES = ("staff", "patient", "service")
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
ACTOR_RE = re.compile(r"^[A-Za-z0-9._@-]{1,64}$")
SENSITIVE_KEYS = frozenset({
    "ssn", "password", "password_hash", "token", "secret", "api_key",
    "access_token", "refresh_token", "code", "enrollment_code",
})
SYNTHETIC_NOTICE = "Synthetic demonstration, not clinical decision support"
READ_NOTICE = "Observed access only. Does not indicate understanding."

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
    fixed = os.environ.get("VISITTRAY_NOW", "").strip()
    if fixed:
        return fixed
    return datetime.now(timezone.utc).isoformat()


def parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def add_seconds(iso: str, seconds: int) -> str:
    return (parse_utc(iso) + timedelta(seconds=seconds)).astimezone(timezone.utc).isoformat()


def env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, value))


def patient_access_ttl_seconds() -> int:
    return env_int("VISITTRAY_PATIENT_ACCESS_TTL_MIN", 30, 1, 24 * 60) * 60


def patient_refresh_ttl_seconds() -> int:
    return env_int("VISITTRAY_PATIENT_REFRESH_TTL_DAYS", 14, 1, 90) * 86400


def staff_token_ttl_seconds() -> int:
    return env_int("VISITTRAY_STAFF_TOKEN_MAX_DAYS", 30, 1, 30) * 86400


def enrollment_ttl_seconds() -> int:
    return env_int("VISITTRAY_ENROLLMENT_TTL_HOURS", 24, 1, 168) * 3600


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
    principal_type: str = "staff"
    subject_person_id: int | None = None
    scopes: str = ""
    expires_at: str | None = None
    chain_id: str = ""

    def has(self, role: str) -> bool:
        return ROLES.index(self.role) >= ROLES.index(role)

    def require(self, role: str) -> None:
        if not self.has(role):
            raise Forbidden(f"role '{role}' required")

    def require_staff(self) -> None:
        if self.principal_type != "staff":
            raise Forbidden("staff principal required")

    def require_patient(self) -> None:
        if self.principal_type != "patient" or self.subject_person_id is None:
            raise Forbidden("patient principal required")

    @property
    def is_patient(self) -> bool:
        return self.principal_type == "patient"


ANONYMOUS = Principal("anonymous", "read", 0, principal_type="anonymous")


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

    def migrate(self, db: sqlite3.Connection) -> None:
        """Apply numbered SQL migrations after the base schema exists."""
        from .migrate import apply_migrations
        apply_migrations(db, self.database)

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

    def create_token(self, actor: str, role: str, *, principal_type: str = "staff",
                     subject_person_id: int | None = None, ttl_seconds: int | None = None,
                     kind: str = "access", parent_token_id: int | None = None,
                     chain_id: str = "", device_label: str = "", scopes: str = "",
                     audit_actor: str = "cli") -> str:
        """Create a bearer token. The plaintext is returned once and never stored."""
        if not ACTOR_RE.fullmatch(actor or ""):
            raise BadRequest("actor must be 1-64 characters of A-Z a-z 0-9 . _ @ -")
        if role not in ROLES:
            raise BadRequest(f"role must be one of {', '.join(ROLES)}")
        if principal_type not in PRINCIPAL_TYPES:
            raise BadRequest("principal_type must be staff, patient, or service")
        if principal_type == "patient":
            if subject_person_id is None:
                raise BadRequest("patient tokens require subject_person_id")
            if role == "admin":
                raise BadRequest("patient tokens cannot be admin")
        if principal_type == "service" and role == "admin":
            raise BadRequest("service tokens cannot be admin")
        if kind not in {"access", "refresh"}:
            raise BadRequest("kind must be access or refresh")
        if ttl_seconds is None:
            ttl_seconds = patient_access_ttl_seconds() if principal_type == "patient" and kind == "access" \
                else patient_refresh_ttl_seconds() if principal_type == "patient" \
                else staff_token_ttl_seconds()
        token = secrets.token_urlsafe(32)
        now = utc_now()
        chain = chain_id or secrets.token_hex(16)
        with self.connect() as db:
            cur = db.execute(
                "INSERT INTO api_tokens(actor,role,principal_type,subject_person_id,scopes,token_sha256,"
                "token_kind,created_at,expires_at,parent_token_id,chain_id,device_label,legacy) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0)",
                (actor, role, principal_type, subject_person_id, scopes, self._digest(token),
                 kind, now, add_seconds(now, ttl_seconds), parent_token_id, chain,
                 parse_text(device_label, "device_label", 80)))
            self.audit(db, audit_actor, "create_token", "api_token", cur.lastrowid,
                       {"actor": actor, "role": role, "principal_type": principal_type,
                        "kind": kind})
        return token

    def revoke_token(self, token_id: int) -> None:
        with self.connect() as db:
            cur = db.execute("UPDATE api_tokens SET revoked_at=? WHERE token_id=? AND revoked_at IS NULL",
                             (utc_now(), token_id))
            if not cur.rowcount:
                raise NotFound(f"no active token {token_id}")
            self.audit(db, "cli", "revoke_token", "api_token", token_id)

    def revoke_chain(self, chain_id: str, actor: str, action: str = "revoke_token") -> None:
        if not chain_id:
            return
        now = utc_now()
        with self.connect() as db:
            db.execute("UPDATE api_tokens SET revoked_at=? WHERE chain_id=? AND revoked_at IS NULL",
                       (now, chain_id))
            self.audit(db, actor, action, "api_token", chain_id)

    def list_tokens(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = [dict(r) for r in db.execute(
                "SELECT token_id,actor,role,principal_type,subject_person_id,token_kind,created_at,"
                "expires_at,revoked_at,legacy FROM api_tokens ORDER BY token_id")]
        now = utc_now()
        for row in rows:
            expired = bool(row["expires_at"] and row["expires_at"] <= now and not row["revoked_at"])
            row["expired"] = expired
            row["legacy"] = bool(row["legacy"])
        return rows

    def authenticate(self, token: str) -> Principal | None:
        if not token or len(token) > 256:
            return None
        now = utc_now()
        with self.connect() as db:
            row = db.execute(
                "SELECT token_id,actor,role,principal_type,subject_person_id,scopes,expires_at,chain_id,"
                "token_kind FROM api_tokens WHERE token_sha256=? AND revoked_at IS NULL",
                (self._digest(token),)).fetchone()
            if row is None or row["token_kind"] != "access":  # noqa: S105 - column value, not a secret
                return None
            if row["expires_at"] and row["expires_at"] <= now:
                return None
            db.execute("UPDATE api_tokens SET last_used_at=? WHERE token_id=?", (now, row["token_id"]))
        return Principal(row["actor"], row["role"], row["token_id"], row["principal_type"],
                         row["subject_person_id"], row["scopes"] or "", row["expires_at"],
                         row["chain_id"] or "")

    def lookup_refresh(self, token: str) -> dict[str, Any] | None:
        if not token or len(token) > 256:
            return None
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM api_tokens WHERE token_sha256=? AND token_kind='refresh'",
                (self._digest(token),)).fetchone()
        return None if row is None else dict(row)


RouteFunc = Callable[[Any, Principal, dict[str, str], dict[str, str], dict[str, Any]], tuple[int, Any]]


@dataclass(frozen=True)
class Route:
    method: str
    pattern: re.Pattern[str]
    role: str
    func: RouteFunc
    auth: bool = True


def route(method: str, pattern: str, role: str, func: RouteFunc, *, auth: bool = True) -> Route:
    return Route(method, re.compile(pattern), role, func, auth)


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
            if matched.auth:
                principal = self._principal()
                if principal is None:
                    return self._send(401, {"error": "unauthorized"}, {"WWW-Authenticate": "Bearer"})
                principal.require(matched.role)
            else:
                principal = ANONYMOUS
            match = matched.pattern.fullmatch(path)
            params = match.groupdict() if match else {}
            raw_query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=50)
            query = {k: v[-1] for k, v in raw_query.items()}
            body = self._read_json() if method in {"POST", "PUT"} else {}
            self.service.request_headers = {k: v for k, v in self.headers.items()}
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
        self._dispatch("PUT")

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
        legacy = [t for t in service.list_tokens() if t.get("legacy") and not t.get("revoked_at")]
        if legacy:
            logging.getLogger("service.access").warning(
                "%s legacy token(s) received expiry during migration; rotate them with create-token",
                len(legacy))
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
