# Copyright 2026 Roy Woods
"""Dependency-free, server-rendered web UI core (stdlib only).

Shared verbatim by the aliastry, casendex, visittray and pairclerk web UIs
(see docs/WEB_UI_DEVELOPER_SPEC.md). It deliberately ships no JavaScript at all.

Security properties (each one has tests in the repositories that vendor this file):

* Escape-by-default rendering: :func:`render` HTML-escapes every substituted value unless it is a
  :class:`Markup` produced by this module, so record text can never become markup (no XSS).
* Authentication is required for every page except ``/login`` and ``/static/ui.css``. Login exchanges an
  operator-issued bearer token for a server-side session; the browser only ever holds a random session id in
  an ``HttpOnly; SameSite=Strict`` cookie (``Secure`` when TLS is on). Sessions expire after idle and absolute
  timeouts and the id is rotated at login.
* Role checks on every route (``read < write < admin`` by default) plus object-level checks in page handlers.
* CSRF: every POST must carry the per-session token (constant-time compare) and must not be cross-site
  (``Origin`` / ``Sec-Fetch-Site`` checks).
* Host-header allow-list (DNS-rebinding defence), loopback bind by default, TLS or an explicit trusted
  TLS-proxy flag required beyond loopback.
* Strict security headers: CSP with no script source at all, frame-ancestors none, nosniff, no-referrer,
  no-store, COOP, Permissions-Policy, HSTS under TLS.
* Request bodies are size capped; login attempts are rate limited per client address.
* Access logs contain method, route template and status only: never query strings, bodies, record values,
  tokens or session ids.
"""
from __future__ import annotations

import hmac
import html
import logging
import re
import secrets
import ssl
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

WEBUI_VERSION = "1.0.0"
MAX_FORM_BYTES = 65_536
SESSION_COOKIE = "ui_session"
IDLE_TIMEOUT_SECONDS = 15 * 60
ABSOLUTE_TIMEOUT_SECONDS = 8 * 60 * 60
LOGIN_ATTEMPTS_PER_MINUTE = 10
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
DEFAULT_ROLE_ORDER = ("read", "write", "admin")

CSP = ("default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; "
       "base-uri 'none'")
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

log = logging.getLogger("webui.access")


# --------------------------------------------------------------------------------------------- rendering
class Markup(str):
    """A string that is already safe HTML. Only this module (and page code via :func:`render`) creates it."""

    __slots__ = ()


def escape(value: Any) -> Markup:
    if isinstance(value, Markup):
        return value
    return Markup(html.escape("" if value is None else str(value), quote=True))


_FIELD_RE = re.compile(r"\{([a-z_][a-z0-9_]*)\}")


def render(template: str, **values: Any) -> Markup:
    """Substitute ``{name}`` placeholders, escaping every value that is not :class:`Markup`.

    Unknown placeholders raise ``KeyError`` (fail closed); ``{{``/``}}`` are not used, so CSS braces must live
    in the stylesheet, never in templates.
    """
    return Markup(_FIELD_RE.sub(lambda m: escape(values[m.group(1)]), template))


def when(value: object) -> str:
    """Compact UTC timestamp for tables: '2026-11-14T19:06:42.4+00:00' -> '2026-11-14 19:06:42'."""
    return "" if value is None else str(value)[:19].replace("T", " ")


def join(parts: Iterable[Markup | str], sep: str = "") -> Markup:
    return Markup(escape(sep).join(escape(p) for p in parts))


def table(headers: Iterable[str], rows: Iterable[Iterable[Any]], caption: str = "") -> Markup:
    """Accessible data table; cells are escaped unless they are Markup (e.g. links built with :func:`link`)."""
    head = join(render("<th scope=\"col\">{h}</th>", h=h) for h in headers)
    body = join(render("<tr>{cells}</tr>", cells=join(render("<td>{c}</td>", c=c) for c in row)) for row in rows)
    if not body:
        body = render("<tr><td colspan=\"{n}\">No records.</td></tr>", n=len(list(headers)) or 1)
    cap = render("<caption>{c}</caption>", c=caption) if caption else Markup("")
    return render("<div class=\"table-wrap\"><table>{cap}<thead><tr>{head}</tr></thead>"
                  "<tbody>{body}</tbody></table></div>",
                  cap=cap, head=head, body=body)


def link(href: str, text: Any, **query: Any) -> Markup:
    if not href.startswith("/") or href.startswith("//"):
        raise ValueError("links must be same-origin paths")
    if query:
        href += "?" + urlencode({k: v for k, v in query.items() if v not in (None, "")})
    return render("<a href=\"{href}\">{text}</a>", href=href, text=text)


def definition_list(items: Iterable[tuple[str, Any]]) -> Markup:
    rows = join(render("<dt>{k}</dt><dd>{v}</dd>", k=k, v="" if v is None else v) for k, v in items)
    return render("<div class=\"card\"><dl>{rows}</dl></div>", rows=rows)


# ------------------------------------------------------------------------------------------- principals
@dataclass(frozen=True)
class UIUser:
    """Authenticated person. ``scopes`` optionally restricts which tenants/organisations they may see."""

    actor: str
    role: str
    role_order: tuple[str, ...] = DEFAULT_ROLE_ORDER
    scopes: frozenset[str] | None = None
    extra: tuple[tuple[str, Any], ...] = ()

    def has(self, role: str) -> bool:
        return self.role_order.index(self.role) >= self.role_order.index(role)

    def in_scope(self, scope: str) -> bool:
        return self.scopes is None or scope in self.scopes


Authenticator = Callable[[str], "UIUser | None"]


@dataclass
class Session:
    sid: str
    user: UIUser
    csrf: str
    created: float
    last_seen: float
    flash: list[tuple[str, str]] = field(default_factory=list)


class SessionStore:
    """In-memory server-side sessions. Restarting the UI signs everyone out (documented limitation)."""

    def __init__(self, idle: int = IDLE_TIMEOUT_SECONDS, absolute: int = ABSOLUTE_TIMEOUT_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.idle, self.absolute, self.clock = idle, absolute, clock
        self._items: dict[str, Session] = {}
        self._lock = threading.Lock()

    def create(self, user: UIUser) -> Session:
        now = self.clock()
        session = Session(secrets.token_urlsafe(32), user, secrets.token_urlsafe(32), now, now)
        with self._lock:
            self._purge(now)
            self._items[session.sid] = session
        return session

    def get(self, sid: str | None) -> Session | None:
        if not sid or len(sid) > 128:
            return None
        now = self.clock()
        with self._lock:
            session = self._items.get(sid)
            if session is None:
                return None
            if now - session.last_seen > self.idle or now - session.created > self.absolute:
                del self._items[sid]
                return None
            session.last_seen = now
            return session

    def delete(self, sid: str | None) -> None:
        with self._lock:
            self._items.pop(sid or "", None)

    def _purge(self, now: float) -> None:
        stale = [k for k, s in self._items.items()
                 if now - s.last_seen > self.idle or now - s.created > self.absolute]
        for key in stale:
            del self._items[key]


class RateLimiter:
    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute, self.clock = per_minute, clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self.clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= self.per_minute:
                return False
            hits.append(now)
            return True


# ----------------------------------------------------------------------------------------------- errors
class UIError(Exception):
    """Raised by page code; rendered as an HTML error page with the given status and a safe message."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def require_confirmation(form: dict[str, str], reason_field: str = "reason", max_length: int = 2000,
                         reason_required: bool = True) -> str:
    """Explicit human confirmation for consequential actions: a ticked box and (by default) a written reason."""
    if form.get("confirm") != "yes":
        raise UIError(400, "Tick the confirmation box to confirm this action.")
    if not reason_required and not (form.get(reason_field) or "").strip():
        return ""
    reason = (form.get(reason_field) or "").strip()
    if not reason:
        raise UIError(400, "A reason is required for this action.")
    if len(reason) > max_length:
        raise UIError(400, f"The reason must be at most {max_length} characters.")
    if any(ord(ch) < 32 and ch not in "\t\n\r" for ch in reason):
        raise UIError(400, "The reason contains control characters.")
    return reason


# ------------------------------------------------------------------------------------------------ routes
@dataclass
class Request:
    method: str
    path: str
    params: dict[str, str]
    query: dict[str, str]
    form: dict[str, str]
    user: UIUser
    session: Session
    client: str

    def flash(self, message: str, kind: str = "info") -> None:
        self.session.flash.append((kind, message))


@dataclass
class Response:
    status: int = 200
    body: Markup | str = ""
    headers: dict[str, str] = field(default_factory=dict)
    content_type: str = "text/html; charset=utf-8"


def redirect(location: str, **query: Any) -> Response:
    if not location.startswith("/") or location.startswith("//"):
        raise ValueError("redirects must be same-origin paths")
    if query:
        location += "?" + urlencode({k: v for k, v in query.items() if v not in (None, "")})
    return Response(303, "", {"Location": location})


PageFunc = Callable[[Request], "Response | Markup | tuple[str, Markup]"]


@dataclass(frozen=True)
class Page:
    method: str
    pattern: re.Pattern[str]
    role: str
    func: PageFunc
    name: str


def page(method: str, pattern: str, role: str, func: PageFunc, name: str = "") -> Page:
    return Page(method, re.compile(pattern), role, func, name or pattern)


@dataclass
class UIApp:
    """Everything a handler needs: identity, pages, layout and policy."""

    title: str
    authenticate: Authenticator
    pages: tuple[Page, ...]
    nav: tuple[tuple[str, str, str], ...] = ()  # (href, label, minimum role)
    banner: str = "Synthetic data only. Research and non-clinical use only."
    login_help: str = "Sign in with the access token your operator issued for you."
    error_map: tuple[tuple[type[BaseException], int], ...] = ()
    allowed_hosts: frozenset[str] = LOOPBACK_HOSTS
    sessions: SessionStore = field(default_factory=SessionStore)
    login_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(LOGIN_ATTEMPTS_PER_MINUTE))
    stylesheet: str = ""
    # Called on every request; returning False ends the session (e.g. the token was revoked).
    revalidate: Callable[[UIUser], bool] | None = None


LAYOUT = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{page_title} - {app_title}</title><link rel="stylesheet" href="/static/ui.css"></head>
<body><a class="skip" href="#main">Skip to content</a>
<header><p class="brand">{app_title}</p>{nav}{account}</header>
<p class="banner" role="note">{banner}</p>
<main id="main">{flash}<h1>{page_title}</h1>{content}</main>
<footer><p>Copyright 2026 Roy Woods. {banner}</p></footer></body></html>
"""

BASE_CSS = """/* Copyright 2026 Roy Woods.
   Shared "Woods UI" design system: one stylesheet for every repository's web UI.
   No external fonts, images or scripts (CSP-compatible); light and dark via prefers-color-scheme;
   colour pairs meet WCAG 2.1 AA contrast (4.5:1 text, 3:1 UI). */
:root{color-scheme:light dark;--bg:#f6f7f9;--surface:#fff;--surface-2:#f0f2f5;--text:#16191d;--muted:#4f5965;
--border:#d5d9df;--primary:#2557c7;--primary-text:#fff;--primary-soft:#e8eefb;--danger:#b42318;
--danger-soft:#fdecea;
--success:#1f7a3d;--success-soft:#e7f5ec;--warn:#8a5a00;--warn-soft:#fff5d6;--focus:#f59e0b;--radius:10px;
--shadow:0 1px 2px rgba(16,24,40,.06),0 1px 3px rgba(16,24,40,.08);--font:system-ui,-apple-system,"Segoe UI",
Roboto,"Helvetica Neue",Arial,sans-serif;--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
@media (prefers-color-scheme:dark){:root{--bg:#0f1216;--surface:#171b21;--surface-2:#1f252d;--text:#e8ebef;
--muted:#a9b3bf;--border:#323a45;--primary:#7aa2ff;--primary-text:#0b1220;--primary-soft:#1d2a47;
--danger:#ff8a80;
--danger-soft:#3a1d1b;--success:#6fd18f;--success-soft:#16301f;--warn:#f5c451;--warn-soft:#352a10;
--shadow:0 1px 2px rgba(0,0,0,.4)}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;font-family:var(--font);font-size:1rem;line-height:1.5;color:var(--text);background:var(--bg)}
a{color:var(--primary);text-underline-offset:2px}a:hover{text-decoration-thickness:2px}
:focus-visible{outline:3px solid var(--focus);outline-offset:2px;border-radius:4px}
.skip{position:absolute;left:-9999px;top:.5rem}.skip:focus{left:.5rem;z-index:10;background:var(--surface);
padding:.5rem .75rem;border-radius:var(--radius);box-shadow:var(--shadow)}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
/* app bar */
header,.appbar{position:sticky;top:0;z-index:5;display:flex;flex-wrap:wrap;align-items:center;
gap:.5rem 1.25rem;
padding:.6rem clamp(1rem,3vw,2rem);background:var(--surface);border-bottom:1px solid var(--border);
box-shadow:var(--shadow)}
header .brand,.appbar .brand{margin:0;font-weight:700;font-size:1.05rem;letter-spacing:-.01em;
color:var(--text);
display:flex;align-items:center;gap:.5rem}
header .brand::before,.appbar .brand::before{content:"";width:.9rem;height:.9rem;border-radius:4px;
background:linear-gradient(135deg,var(--primary),#7c4dff)}
header nav ul,.appbar nav ul{list-style:none;display:flex;flex-wrap:wrap;gap:.25rem;margin:0;padding:0}
header nav a,.appbar nav a{display:block;padding:.35rem .7rem;border-radius:999px;color:var(--muted);
text-decoration:none;font-weight:500}
header nav a:hover,.appbar nav a:hover{background:var(--surface-2);color:var(--text)}
header nav a[aria-current],.appbar nav a[aria-current]{background:var(--primary-soft);color:var(--primary)}
.account{margin-left:auto;display:flex;align-items:center;gap:.6rem;color:var(--muted);font-size:.9rem}
.account form{margin:0}
.banner{margin:0;padding:.45rem clamp(1rem,3vw,2rem);font-size:.85rem;background:var(--warn-soft);
color:var(--text);
border-bottom:1px solid var(--border)}
main{max-width:78rem;margin:0 auto;padding:1.5rem clamp(1rem,3vw,2rem) 3rem}
h1{font-size:clamp(1.4rem,2.4vw,1.85rem);letter-spacing:-.02em;margin:.25rem 0 1rem}
h2{font-size:1.2rem;margin:1.5rem 0 .6rem}h3{font-size:1.05rem;margin:1rem 0 .5rem}
footer{max-width:78rem;margin:0 auto;padding:1rem clamp(1rem,3vw,2rem) 2rem;color:var(--muted);
font-size:.85rem}
.muted{color:var(--muted)}code,.mono{font-family:var(--mono);font-size:.9em}
/* cards & layout */
.card,fieldset{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);
padding:1rem 1.25rem;margin:0 0 1rem;box-shadow:var(--shadow)}
fieldset legend{font-weight:600;padding:0 .35rem}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem}
.grid3,.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(12rem,1fr));gap:1rem}
@media (max-width:52rem){.grid2{grid-template-columns:1fr}}
.stat{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:1rem;
box-shadow:var(--shadow)}.stat .value{font-size:1.75rem;font-weight:700;display:block}
.stat .label{color:var(--muted)}
ul.stats{list-style:none;padding:0;margin:0 0 1rem}
.toolbar{display:flex;flex-wrap:wrap;gap:.5rem;align-items:flex-end;margin:0 0 1rem}
.toolbar form{display:flex;flex-wrap:wrap;gap:.5rem;align-items:flex-end}.toolbar label{margin:0}
/* tables */
.table-wrap{overflow-x:auto;border:1px solid var(--border);border-radius:var(--radius);
background:var(--surface);
box-shadow:var(--shadow);margin:0 0 1rem}
table{width:100%;border-collapse:collapse;font-size:.95rem;background:var(--surface)}
caption{text-align:left;font-weight:600;padding:.75rem 1rem;caption-side:top}
th,td{padding:.6rem 1rem;text-align:left;vertical-align:top;border-bottom:1px solid var(--border)}
thead th{background:var(--surface-2);font-size:.8rem;text-transform:uppercase;letter-spacing:.04em;
color:var(--muted)}
tbody tr:hover{background:var(--surface-2)}tbody tr:last-child td{border-bottom:0}
/* forms */
label{display:block;font-weight:600;margin:.75rem 0 .3rem}
input[type=text],input[type=password],input[type=date],input[type=datetime-local],input[type=number],
input[type=search],input[type=email],select,textarea{width:100%;max-width:40rem;padding:.55rem .7rem;
font:inherit;color:var(--text);background:var(--surface);border:1px solid #6b7480;border-radius:8px}
textarea{min-height:7rem;resize:vertical}
.check{display:flex;gap:.5rem;align-items:flex-start;margin:.75rem 0}.check label{display:inline;
font-weight:400;margin:0}
input[type=checkbox]{width:1.15rem;height:1.15rem;accent-color:var(--primary);margin-top:.15rem}
button,.button{display:inline-flex;align-items:center;gap:.4rem;padding:.55rem 1rem;margin:.5rem .4rem 0 0;
font:inherit;font-weight:600;border-radius:8px;border:1px solid transparent;background:var(--primary);
color:var(--primary-text);cursor:pointer;text-decoration:none}
button:hover,.button:hover{filter:brightness(1.08)}
button.secondary,.button.secondary{background:var(--surface);color:var(--text);border-color:var(--border)}
button.danger,.button.danger{background:var(--danger);color:#fff}
@media (prefers-color-scheme:dark){button.danger,.button.danger{color:#1a0b0a}}
.account button,header button{margin:0;padding:.3rem .75rem;background:var(--surface);color:var(--text);
border:1px solid var(--border);font-weight:500}
form.inline,.inline{display:inline}
/* feedback */
.flash,.alert{padding:.75rem 1rem;border-radius:var(--radius);margin:0 0 1rem;border:1px solid var(--border)}
.flash.info,.alert.info{background:var(--success-soft);border-color:var(--success)}
.flash.error,.alert.error,.error{background:var(--danger-soft);border-color:var(--danger)}
p.error{padding:.6rem .9rem;border-radius:8px;border:1px solid var(--danger)}
.pill,.badge{display:inline-block;padding:.1rem .55rem;border-radius:999px;font-size:.8rem;font-weight:600;
background:var(--surface-2);border:1px solid var(--border);color:var(--text)}
.pill.ok{background:var(--success-soft);color:var(--success);border-color:var(--success)}
.pill.warn{background:var(--warn-soft);color:var(--warn);border-color:var(--warn)}
.pill.bad{background:var(--danger-soft);color:var(--danger);border-color:var(--danger)}
.match{background:var(--success-soft)}.partial{background:var(--warn-soft)}
.mismatch{background:var(--danger-soft)}
dl{display:grid;grid-template-columns:max-content 1fr;gap:.35rem 1.25rem;margin:0}dt{font-weight:600;
color:var(--muted)}
dd{margin:0}
.tabs{display:flex;flex-wrap:wrap;gap:.25rem;border-bottom:1px solid var(--border);margin:0 0 1rem}
.tabs a{padding:.5rem .9rem;text-decoration:none;color:var(--muted);border-bottom:2px solid transparent}
.tabs a[aria-current]{color:var(--primary);border-color:var(--primary);font-weight:600}
.msg{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:.75rem 1rem;
margin:.5rem 0;max-width:46rem}.msg.mine{margin-left:auto;background:var(--primary-soft)}
.msg .meta{font-size:.8rem;color:var(--muted)}.prose{white-space:pre-wrap;max-width:46rem}
.login{max-width:28rem;margin:8vh auto}
.stat .num{font-size:1.75rem;font-weight:700;display:block}.stat a{display:block;color:inherit;
text-decoration:none}
.flash.ok{background:var(--success-soft);border-color:var(--success)}
.hint{color:var(--muted);font-size:.9rem}.lead{font-size:1.05rem;color:var(--muted)}
.decision{border-top:1px solid var(--border);margin-top:1rem;padding-top:.5rem}
.article{max-width:46rem}.article table{width:auto}
.pager{display:flex;gap:1rem;align-items:center;margin:0 0 1rem}
.calendar td{height:6.5rem;width:14%}.calendar .day{display:block;font-weight:700;color:var(--muted)}
.event{display:block;margin:.2rem 0;padding:.15rem .4rem;border-radius:6px;font-size:.8rem;
text-decoration:none;color:var(--text);border-left:3px solid var(--border)}
.event.ok{background:var(--success-soft);border-color:var(--success)}
.event.warn{background:var(--warn-soft);border-color:var(--warn)}
details{margin:1rem 0}summary{cursor:pointer;font-weight:600}
.filters{display:flex;flex-wrap:wrap;gap:.5rem;align-items:flex-end;margin:0 0 1rem}
.filters label{margin:0}.filters select,.filters input{width:auto}
.actions{display:flex;flex-wrap:wrap;gap:.25rem;align-items:center}
@media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
@media print{header,.appbar,.banner,footer,form{display:none}body{background:#fff;color:#000}}
"""


# ----------------------------------------------------------------------------------------------- handler
class UIHandler(BaseHTTPRequestHandler):
    app: UIApp
    tls_enabled: bool = False
    timeout = 15
    server_version = "webui"
    sys_version = ""

    # -- plumbing -------------------------------------------------------------------------------------------
    def _write(self, response: Response) -> None:
        raw = str(response.body).encode("utf-8")
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(raw)))
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        if self.tls_enabled:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        for key, value in response.headers.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _cookie(self, name: str) -> str | None:
        for part in (self.headers.get("Cookie") or "").split(";"):
            key, _, value = part.strip().partition("=")
            if key == name:
                return value
        return None

    def _set_cookie(self, value: str, max_age: int | None = None) -> str:
        cookie = f"{SESSION_COOKIE}={value}; Path=/; HttpOnly; SameSite=Strict"
        if self.tls_enabled:
            cookie += "; Secure"
        if max_age is not None:
            cookie += f"; Max-Age={max_age}"
        return cookie

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip()
        if not host:
            return False
        if host.startswith("["):
            name = host[1:].split("]", 1)[0]
        else:
            name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
        return "*" in self.app.allowed_hosts or name.lower() in self.app.allowed_hosts

    def _same_origin(self) -> bool:
        fetch_site = self.headers.get("Sec-Fetch-Site")
        if fetch_site and fetch_site not in ("same-origin", "none"):
            return False
        origin = self.headers.get("Origin")
        if origin == "null":
            # Browsers send "Origin: null" for same-site form posts under Referrer-Policy: no-referrer;
            # accept it only when Fetch Metadata positively says the request is same-origin.
            return fetch_site == "same-origin"
        if origin:
            return urlparse(origin).netloc == (self.headers.get("Host") or "")
        return True

    def _read_form(self) -> dict[str, str]:
        header = self.headers.get("Content-Length")
        if header is None:
            return {}
        try:
            length = int(header)
        except ValueError as exc:
            raise UIError(400, "Invalid request.") from exc
        if length < 0:
            raise UIError(400, "Invalid request.")
        if length > MAX_FORM_BYTES:
            raise UIError(413, "The submitted form is too large.")
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        raw = self.rfile.read(length) if length else b""
        if ctype != "application/x-www-form-urlencoded":
            raise UIError(415, "Forms must be submitted as application/x-www-form-urlencoded.")
        try:
            parsed = parse_qs(raw.decode("utf-8"), keep_blank_values=True, max_num_fields=100, strict_parsing=False)
        except (UnicodeDecodeError, ValueError) as exc:
            raise UIError(400, "Invalid form encoding.") from exc
        return {k: v[-1] for k, v in parsed.items()}

    # -- page assembly --------------------------------------------------------------------------------------
    def _layout(self, title: str, content: Markup, session: Session | None, status: int = 200,
                headers: dict[str, str] | None = None) -> Response:
        user = session.user if session else None
        nav = Markup("")
        account = Markup("")
        flash = Markup("")
        if user and session:
            current = urlparse(self.path).path
            items = []
            for href, label, role in self.app.nav:
                if user.has(role):
                    attr = Markup(" aria-current=\"page\"") if current == href else Markup("")
                    items.append(render("<li><a href=\"{href}\"{attr}>{label}</a></li>", href=href, attr=attr,
                                        label=label))
            nav = render("<nav aria-label=\"Main\"><ul>{items}</ul></nav>", items=join(items))
            account = render(
                "<div class=\"account\"><span>Signed in as <strong>{actor}</strong> ({role})</span>"
                "<form class=\"inline\" method=\"post\" action=\"/logout\"><input type=\"hidden\" name=\"csrf\" "
                "value=\"{csrf}\"><button type=\"submit\">Sign out</button></form></div>",
                actor=user.actor, role=user.role, csrf=session.csrf)
            flash = join(render("<p class=\"flash {kind}\" role=\"status\">{msg}</p>", kind=k, msg=m)
                         for k, m in session.flash)
            session.flash.clear()
        body = render(LAYOUT, page_title=title, app_title=self.app.title, nav=nav, account=account,
                      banner=self.app.banner, flash=flash, content=content)
        return Response(status, body, headers or {})

    def _error(self, status: int, message: str, session: Session | None) -> Response:
        titles = {400: "Request not accepted", 401: "Sign in required", 403: "Not permitted", 404: "Not found",
                  405: "Method not allowed", 409: "Conflict", 413: "Too large", 415: "Unsupported form",
                  429: "Too many attempts", 500: "Something went wrong"}
        content = render("<p role=\"alert\">{message}</p><p><a href=\"/\">Return to the start page</a></p>",
                         message=message)
        return self._layout(titles.get(status, "Error"), content, session, status)

    def _login_page(self, error: str = "", status: int = 200, session: Session | None = None) -> Response:
        # A pre-session CSRF token is not needed: login sets a fresh session and the form is same-site only.
        content = render(
            "{err}<p>{help}</p><form method=\"post\" action=\"/login\" autocomplete=\"off\">"
            "<label for=\"token\">Access token</label>"
            "<input id=\"token\" name=\"token\" type=\"password\" required maxlength=\"512\" "
            "autocomplete=\"off\" spellcheck=\"false\">"
            "<button type=\"submit\">Sign in</button></form>",
            err=render("<p class=\"flash error\" role=\"alert\">{e}</p>", e=error) if error else Markup(""),
            help=self.app.login_help)
        return self._layout("Sign in", render("<div class=\"card login\">{c}</div>", c=content), session, status)

    # -- dispatch -------------------------------------------------------------------------------------------
    def _dispatch(self, method: str) -> None:
        session: Session | None = None
        status_for_log: int = 500
        route_name = "-"
        try:
            if not self._host_ok():
                response = Response(400, "Invalid Host header", content_type="text/plain; charset=utf-8")
                status_for_log = 400
                return self._write(response)
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/static/ui.css" and method in ("GET", "HEAD"):
                route_name = "static"
                response = Response(200, BASE_CSS + self.app.stylesheet, content_type="text/css; charset=utf-8")
                status_for_log = 200
                return self._write(response)
            session = self.app.sessions.get(self._cookie(SESSION_COOKIE))
            if session is not None and self.app.revalidate is not None and not self.app.revalidate(session.user):
                self.app.sessions.delete(session.sid)
                session = None
            if path == "/login":
                route_name = "login"
                response = self._handle_login(method, session)
                status_for_log = response.status
                return self._write(response)
            if path == "/logout":
                route_name = "logout"
                response = self._handle_logout(method, session)
                status_for_log = response.status
                return self._write(response)
            if session is None:
                status_for_log = 303
                return self._write(redirect("/login"))
            candidates = [p for p in self.app.pages if p.pattern.fullmatch(path)]
            if not candidates:
                raise UIError(404, "That page does not exist.")
            matched = next((p for p in candidates if p.method == method), None)
            if matched is None:
                raise UIError(405, "That action is not available here.")
            route_name = matched.name
            form: dict[str, str] = {}
            if method == "POST":
                if not self._same_origin():
                    raise UIError(403, "Cross-site form submissions are refused.")
                form = self._read_form()
                if not hmac.compare_digest(form.get("csrf", ""), session.csrf):
                    raise UIError(403, "Your form expired or was not sent from this site. Reload and try again.")
            if not session.user.has(matched.role):
                raise UIError(403, "Your role does not allow this page or action.")
            match = matched.pattern.fullmatch(path)
            raw_query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=50)
            query = {k: v[-1] for k, v in raw_query.items()}
            request = Request(method, path, match.groupdict() if match else {}, query,
                              form, session.user, session, self.client_address[0])
            result = matched.func(request)
            if isinstance(result, Response):
                response = result
            else:
                title, content = result if isinstance(result, tuple) else (self.app.title, result)
                response = self._layout(title, content, session)
            status_for_log = response.status
            return self._write(response)
        except UIError as exc:
            status_for_log = exc.status
            return self._write(self._error(exc.status, exc.message, session))
        except Exception as exc:  # noqa: BLE001 - mapped below; unknown errors are generic
            for exc_type, status in self.app.error_map:
                if isinstance(exc, exc_type):
                    status_for_log = status
                    message = str(exc) if status == 400 else {
                        409: "That change conflicts with existing data.",
                        403: "Your role does not allow this page or action.",
                        404: "That record does not exist or is not visible to you."}.get(status, "Request failed.")
                    return self._write(self._error(status, message, session))
            logging.getLogger("webui.error").error("unhandled %s on %s %s", type(exc).__name__, method, route_name)
            status_for_log = 500
            return self._write(self._error(500, "The request could not be completed.", session))
        finally:
            log.info("%s %s %s", method, route_name, status_for_log)

    def _handle_login(self, method: str, session: Session | None) -> Response:
        if method == "GET":
            if session is not None:
                return redirect("/")
            return self._login_page()
        if method != "POST":
            raise UIError(405, "That action is not available here.")
        if not self._same_origin():
            raise UIError(403, "Cross-site form submissions are refused.")
        if not self.app.login_limiter.allow(self.client_address[0]):
            return self._login_page("Too many sign-in attempts. Wait a minute and try again.", 429)
        form = self._read_form()
        token = (form.get("token") or "").strip()
        user = self.app.authenticate(token) if token and len(token) <= 512 else None
        if user is None:
            return self._login_page("Sign-in failed. Check the access token.", 401)
        if session is not None:
            self.app.sessions.delete(session.sid)
        fresh = self.app.sessions.create(user)
        return Response(303, "", {"Location": "/", "Set-Cookie": self._set_cookie(fresh.sid)})

    def _handle_logout(self, method: str, session: Session | None) -> Response:
        if method != "POST":
            raise UIError(405, "Use the Sign out button.")
        if session is None:
            return redirect("/login")
        if not self._same_origin():
            raise UIError(403, "Cross-site form submissions are refused.")
        form = self._read_form()
        if not hmac.compare_digest(form.get("csrf", ""), session.csrf):
            raise UIError(403, "Your form expired or was not sent from this site. Reload and try again.")
        self.app.sessions.delete(session.sid)
        return Response(303, "", {"Location": "/login", "Set-Cookie": self._set_cookie("", 0)})

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        self._dispatch("GET")

    def do_HEAD(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def _not_allowed(self) -> None:
        self._write(Response(405, "Method not allowed", content_type="text/plain; charset=utf-8"))

    do_PUT = _not_allowed  # noqa: N815
    do_DELETE = _not_allowed  # noqa: N815
    do_PATCH = _not_allowed  # noqa: N815

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        """Suppressed: _dispatch logs method, route template and status only."""

    def log_message(self, fmt: str, *args: Any) -> None:
        log.info("http-server %s", fmt.split(" ")[0] if fmt else "-")


# ------------------------------------------------------------------------------------------------ forms
def csrf_field(request: Request) -> Markup:
    return render("<input type=\"hidden\" name=\"csrf\" value=\"{csrf}\">", csrf=request.session.csrf)


def post_form(request: Request, action: str, inner: Markup, button: str, css: str = "",
              confirm_reason: bool = False, reason_label: str = "Reason (required)",
              confirm_only: bool = False) -> Markup:
    """A POST form with the CSRF token and, for consequential actions, an explicit confirmation block."""
    if not action.startswith("/") or action.startswith("//"):
        raise ValueError("form actions must be same-origin paths")
    uid = re.sub(r"[^a-z0-9]", "-", action.lower()).strip("-")
    confirm = Markup("")
    if confirm_only:
        confirm = render(
            "<p class=\"check\"><input type=\"checkbox\" id=\"confirm-{uid}\" name=\"confirm\" value=\"yes\" required>"
            " <label for=\"confirm-{uid}\">I have reviewed this and confirm the action.</label></p>", uid=uid)
    if confirm_reason:
        confirm = render(
            "<label for=\"reason-{uid}\">{reason_label}</label>"
            "<textarea id=\"reason-{uid}\" name=\"reason\" required maxlength=\"2000\"></textarea>"
            "<p class=\"check\"><input type=\"checkbox\" id=\"confirm-{uid}\" name=\"confirm\" value=\"yes\" required>"
            " <label for=\"confirm-{uid}\">I have reviewed the evidence and confirm this action.</label></p>",
            uid=uid, reason_label=reason_label)
    return render("<form method=\"post\" action=\"{action}\">{csrf}{inner}{confirm}"
                  "<button type=\"submit\" class=\"{css}\">{button}</button></form>",
                  action=action, csrf=csrf_field(request), inner=inner, confirm=confirm, css=css, button=button)


def text_input(name: str, label: str, value: Any = "", kind: str = "text", required: bool = False,
               maxlength: int = 200) -> Markup:
    req = Markup(" required") if required else Markup("")
    return render("<label for=\"f-{name}\">{label}</label><input id=\"f-{name}\" name=\"{name}\" type=\"{kind}\" "
                  "value=\"{value}\" maxlength=\"{maxlength}\"{req}>", name=name, label=label, value=value or "",
                  kind=kind, maxlength=maxlength, req=req)


def textarea(name: str, label: str, value: Any = "", required: bool = False, maxlength: int = 20000) -> Markup:
    req = Markup(" required") if required else Markup("")
    return render("<label for=\"f-{name}\">{label}</label><textarea id=\"f-{name}\" name=\"{name}\" "
                  "maxlength=\"{maxlength}\"{req}>{value}</textarea>", name=name, label=label, value=value or "",
                  maxlength=maxlength, req=req)


def select(name: str, label: str, options: Iterable[tuple[str, str]], selected: Any = "") -> Markup:
    opts = join(render("<option value=\"{v}\"{sel}>{t}</option>", v=v, t=t,
                       sel=Markup(" selected") if str(selected) == str(v) else Markup("")) for v, t in options)
    return render("<label for=\"f-{name}\">{label}</label><select id=\"f-{name}\" name=\"{name}\">{opts}</select>",
                  name=name, label=label, opts=opts)


def get_form(action: str, inner: Markup, button: str = "Apply") -> Markup:
    return render("<form method=\"get\" action=\"{action}\" role=\"search\">{inner}"
                  "<button type=\"submit\">{button}</button></form>", action=action, inner=inner, button=button)


# ----------------------------------------------------------------------------------------------- server
def make_ui_handler(app: UIApp) -> type[UIHandler]:
    return type("UIHandlerBound", (UIHandler,), {"app": app})


def build_ui_server(app: UIApp, host: str = "127.0.0.1", port: int = 0, tls_cert: str | None = None,
                    tls_key: str | None = None, behind_tls_proxy: bool = False) -> ThreadingHTTPServer:
    """Loopback by default; beyond loopback requires TLS (or a declared trusted TLS proxy) and an explicit
    allowed-host list on the app."""
    if bool(tls_cert) != bool(tls_key):
        raise ValueError("--tls-cert and --tls-key must be given together")
    if host not in LOOPBACK_HOSTS and not tls_cert and not behind_tls_proxy:
        raise ValueError("binding beyond loopback requires --tls-cert/--tls-key or --behind-tls-proxy")
    if host not in LOOPBACK_HOSTS and app.allowed_hosts == LOOPBACK_HOSTS:
        raise ValueError("binding beyond loopback requires --allowed-host for the public host name")
    handler = make_ui_handler(app)
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    if tls_cert and tls_key:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(tls_cert, tls_key)
        server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
        handler.tls_enabled = True
    if behind_tls_proxy:
        handler.tls_enabled = True  # cookies get Secure and HSTS is sent; the proxy terminates TLS
    return server


def add_ui_arguments(parser: Any, default_port: int) -> None:
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=default_port)
    parser.add_argument("--tls-cert")
    parser.add_argument("--tls-key")
    parser.add_argument("--behind-tls-proxy", action="store_true",
                        help="allow plain HTTP beyond loopback behind a trusted TLS-terminating proxy")
    parser.add_argument("--allowed-host", action="append", default=[],
                        help="extra Host header value to accept (repeatable); required beyond loopback")


def serve_ui(app: UIApp, args: Any, label: str) -> None:
    if args.allowed_host:
        app.allowed_hosts = LOOPBACK_HOSTS | frozenset(h.lower() for h in args.allowed_host)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    server = build_ui_server(app, args.host, args.port, args.tls_cert, args.tls_key, args.behind_tls_proxy)
    scheme = "https" if args.tls_cert else "http"
    print(f"{label} web UI on {scheme}://{args.host}:{server.server_address[1]}/ (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
