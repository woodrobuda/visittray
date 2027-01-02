// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Clean-room, server-rendered web UI (no JavaScript). Behaviour matches the Python console.

use std::collections::{HashMap, VecDeque};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use axum::body::Bytes;
use axum::extract::{Path, Query, State};
use axum::http::{header, HeaderMap, HeaderValue, Method, StatusCode, Uri};
use axum::response::Response;
use axum::routing::{get, post};
use axum::Router;
use rand::RngCore;
use serde_json::{json, Value};
use subtle::ConstantTimeEq;

use crate::error::AppError;
use crate::parse::parse_int_str;
use crate::service::Visittray;
use crate::store::Principal;

const SESSION_COOKIE: &str = "ui_session";
const IDLE: Duration = Duration::from_secs(15 * 60);
const ABSOLUTE: Duration = Duration::from_secs(8 * 60 * 60);
const MAX_FORM: usize = 65_536;
const LOGIN_PER_MINUTE: usize = 10;
const CSS: &str = include_str!("ui.css");
const BANNER: &str = "Synthetic data only. Research and non-clinical use only.";

#[derive(Clone)]
pub struct UiState {
    pub pc: Arc<Visittray>,
    pub(crate) sessions: Arc<Mutex<SessionStore>>,
    pub(crate) limiter: Arc<Mutex<RateLimiter>>,
    pub tls_enabled: bool,
    pub allowed_hosts: Vec<String>,
}

#[derive(Clone)]
struct Session {
    sid: String,
    user: Principal,
    csrf: String,
    created: Instant,
    last_seen: Instant,
    flash: Vec<(String, String)>,
}

pub(crate) struct SessionStore {
    items: HashMap<String, Session>,
}

impl SessionStore {
    fn new() -> Self {
        Self { items: HashMap::new() }
    }

    fn create(&mut self, user: Principal) -> Session {
        self.purge();
        let session = Session {
            sid: random_token(),
            user,
            csrf: random_token(),
            created: Instant::now(),
            last_seen: Instant::now(),
            flash: Vec::new(),
        };
        self.items.insert(session.sid.clone(), session.clone());
        session
    }

    fn get(&mut self, sid: &str) -> Option<Session> {
        if sid.is_empty() || sid.len() > 128 {
            return None;
        }
        let now = Instant::now();
        let session = self.items.get_mut(sid)?;
        if now.duration_since(session.last_seen) > IDLE || now.duration_since(session.created) > ABSOLUTE {
            self.items.remove(sid);
            return None;
        }
        session.last_seen = now;
        Some(session.clone())
    }

    fn delete(&mut self, sid: &str) {
        self.items.remove(sid);
    }

    fn save_flash(&mut self, sid: &str, flash: Vec<(String, String)>) {
        if let Some(s) = self.items.get_mut(sid) {
            s.flash = flash;
        }
    }

    fn take_flash(&mut self, sid: &str) -> Vec<(String, String)> {
        self.items
            .get_mut(sid)
            .map(|s| std::mem::take(&mut s.flash))
            .unwrap_or_default()
    }

    fn purge(&mut self) {
        let now = Instant::now();
        self.items
            .retain(|_, s| now.duration_since(s.last_seen) <= IDLE && now.duration_since(s.created) <= ABSOLUTE);
    }
}

pub(crate) struct RateLimiter {
    hits: HashMap<String, VecDeque<Instant>>,
}

impl RateLimiter {
    fn new() -> Self {
        Self { hits: HashMap::new() }
    }

    fn allow(&mut self, key: &str) -> bool {
        let now = Instant::now();
        let hits = self.hits.entry(key.to_string()).or_default();
        while hits
            .front()
            .is_some_and(|t| now.duration_since(*t) > Duration::from_secs(60))
        {
            hits.pop_front();
        }
        if hits.len() >= LOGIN_PER_MINUTE {
            return false;
        }
        hits.push_back(now);
        true
    }
}

fn random_token() -> String {
    let mut bytes = [0u8; 32];
    rand::thread_rng().fill_bytes(&mut bytes);
    base64::Engine::encode(&base64::engine::general_purpose::URL_SAFE_NO_PAD, bytes)
}

pub fn router(state: UiState) -> Router {
    Router::new()
        .route("/static/ui.css", get(css))
        .route("/login", get(login_get).post(login_post))
        .route("/logout", post(logout))
        .route("/", get(home))
        .route("/people", get(people))
        .route("/people/new", get(person_form).post(person_create))
        .route("/people/:person_id", get(person))
        .route("/appointments", get(appointments))
        .route("/appointments/new", get(appointment_form).post(appointment_create))
        .route("/documents", get(documents))
        .route("/documents/new", get(document_form).post(document_create))
        .route("/documents/:document_id", get(document))
        .route("/documents/:document_id/decision", post(document_decide))
        .route("/reviews", get(reviews))
        .route("/reviews/new", get(review_form).post(review_create))
        .route("/reviews/:review_id", get(review))
        .route("/reviews/:review_id/resolve", post(review_resolve))
        .route("/audit", get(audit))
        .fallback(ui_fallback)
        .with_state(state)
}

fn escape(value: &str) -> String {
    value
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#x27;")
}

fn html_response(status: StatusCode, body: String, tls: bool, extra: Vec<(header::HeaderName, String)>) -> Response {
    let mut response = Response::new(body.into());
    *response.status_mut() = status;
    let headers = response.headers_mut();
    headers.insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("text/html; charset=utf-8"),
    );
    apply_security(headers, tls);
    for (k, v) in extra {
        if let Ok(val) = HeaderValue::from_str(&v) {
            headers.insert(k, val);
        }
    }
    response
}

fn apply_security(headers: &mut HeaderMap, tls: bool) {
    headers.insert(
        header::CONTENT_SECURITY_POLICY,
        HeaderValue::from_static(
            "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        ),
    );
    headers.insert(header::X_CONTENT_TYPE_OPTIONS, HeaderValue::from_static("nosniff"));
    headers.insert(header::X_FRAME_OPTIONS, HeaderValue::from_static("DENY"));
    headers.insert(header::REFERRER_POLICY, HeaderValue::from_static("no-referrer"));
    headers.insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
    headers.insert(
        header::HeaderName::from_static("cross-origin-opener-policy"),
        HeaderValue::from_static("same-origin"),
    );
    headers.insert(
        header::HeaderName::from_static("cross-origin-resource-policy"),
        HeaderValue::from_static("same-origin"),
    );
    headers.insert(
        header::HeaderName::from_static("permissions-policy"),
        HeaderValue::from_static("camera=(), microphone=(), geolocation=()"),
    );
    if tls {
        headers.insert(
            header::STRICT_TRANSPORT_SECURITY,
            HeaderValue::from_static("max-age=31536000"),
        );
    }
}

fn redirect(location: &str, cookie: Option<String>) -> Response {
    let mut extra = vec![(header::LOCATION, location.to_string())];
    if let Some(c) = cookie {
        extra.push((header::SET_COOKIE, c));
    }
    html_response(StatusCode::SEE_OTHER, String::new(), false, extra)
}

fn cookie_header(state: &UiState, value: &str, max_age: Option<i64>) -> String {
    let mut cookie = format!("{SESSION_COOKIE}={value}; Path=/; HttpOnly; SameSite=Strict");
    if state.tls_enabled {
        cookie.push_str("; Secure");
    }
    if let Some(age) = max_age {
        cookie.push_str(&format!("; Max-Age={age}"));
    }
    cookie
}

fn cookie_value(headers: &HeaderMap) -> Option<String> {
    let raw = headers.get(header::COOKIE)?.to_str().ok()?;
    for part in raw.split(';') {
        let (k, v) = part.trim().split_once('=')?;
        if k == SESSION_COOKIE {
            return Some(v.to_string());
        }
    }
    None
}

fn host_ok(state: &UiState, headers: &HeaderMap) -> bool {
    let host = headers
        .get(header::HOST)
        .and_then(|v| v.to_str().ok())
        .unwrap_or("")
        .trim();
    if host.is_empty() {
        return false;
    }
    let name = if let Some(rest) = host.strip_prefix('[') {
        rest.split(']').next().unwrap_or("")
    } else if host.matches(':').count() == 1 {
        host.rsplit_once(':').map(|(n, _)| n).unwrap_or(host)
    } else {
        host
    };
    let name = name.to_ascii_lowercase();
    state.allowed_hosts.iter().any(|h| h == "*" || h == &name)
}

fn same_origin(headers: &HeaderMap) -> bool {
    let fetch_site = headers.get("sec-fetch-site").and_then(|v| v.to_str().ok());
    if let Some(site) = fetch_site {
        if site != "same-origin" && site != "none" {
            return false;
        }
    }
    let origin = headers.get(header::ORIGIN).and_then(|v| v.to_str().ok());
    if origin == Some("null") {
        return fetch_site == Some("same-origin");
    }
    if let Some(origin) = origin {
        let host = headers.get(header::HOST).and_then(|v| v.to_str().ok()).unwrap_or("");
        return origin.split("://").nth(1).unwrap_or("") == host;
    }
    true
}

fn parse_form(headers: &HeaderMap, body: &Bytes) -> Result<HashMap<String, String>, (u16, String)> {
    if body.len() > MAX_FORM {
        return Err((413, "The submitted form is too large.".into()));
    }
    let ctype = headers
        .get(header::CONTENT_TYPE)
        .and_then(|v| v.to_str().ok())
        .unwrap_or("")
        .split(';')
        .next()
        .unwrap_or("")
        .trim()
        .to_ascii_lowercase();
    if !body.is_empty() && ctype != "application/x-www-form-urlencoded" {
        return Err((
            415,
            "Forms must be submitted as application/x-www-form-urlencoded.".into(),
        ));
    }
    let parsed = form_urlencoded::parse(body).into_owned();
    Ok(parsed.collect())
}

fn layout(title: &str, content: &str, session: Option<&Session>, flash: &[(String, String)]) -> String {
    let (nav, account, flash_html) = if let Some(session) = session {
        let items = [
            ("/", "Overview", "read"),
            ("/people", "Directory", "read"),
            ("/appointments", "Appointments", "read"),
            ("/documents", "Documents", "read"),
            ("/reviews", "Review queue", "read"),
            ("/audit", "Audit trail", "admin"),
        ];
        let mut nav = String::from("<nav aria-label=\"Main\"><ul>");
        for (href, label, role) in items {
            if session.user.has(role) {
                nav.push_str(&format!("<li><a href=\"{href}\">{label}</a></li>"));
            }
        }
        nav.push_str("</ul></nav>");
        let account = format!(
            "<div class=\"account\"><span>Signed in as <strong>{}</strong> ({})</span>\
             <form class=\"inline\" method=\"post\" action=\"/logout\"><input type=\"hidden\" name=\"csrf\" value=\"{}\">\
             <button type=\"submit\">Sign out</button></form></div>",
            escape(&session.user.actor),
            escape(&session.user.role),
            escape(&session.csrf)
        );
        let flash_html: String = flash
            .iter()
            .map(|(k, m)| format!("<p class=\"flash {}\" role=\"status\">{}</p>", escape(k), escape(m)))
            .collect();
        (nav, account, flash_html)
    } else {
        (String::new(), String::new(), String::new())
    };
    format!(
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\
         <title>{} - Visittray</title><link rel=\"stylesheet\" href=\"/static/ui.css\"></head>\
         <body><a class=\"skip\" href=\"#main\">Skip to content</a>\
         <header><p class=\"brand\">Visittray</p>{}{}</header>\
         <p class=\"banner\" role=\"note\">{}</p>\
         <main id=\"main\">{}<h1>{}</h1>{}</main>\
         <footer><p>Copyright 2026 Roy Woods. {}</p></footer></body></html>",
        escape(title),
        nav,
        account,
        escape(BANNER),
        flash_html,
        escape(title),
        content,
        escape(BANNER)
    )
}

fn error_page(state: &UiState, status: u16, message: &str, session: Option<&Session>) -> Response {
    let title = match status {
        400 => "Request not accepted",
        401 => "Sign in required",
        403 => "Not permitted",
        404 => "Not found",
        405 => "Method not allowed",
        409 => "Conflict",
        413 => "Too large",
        415 => "Unsupported form",
        429 => "Too many attempts",
        _ => "Something went wrong",
    };
    let content = format!(
        "<p role=\"alert\">{}</p><p><a href=\"/\">Return to the start page</a></p>",
        escape(message)
    );
    html_response(
        StatusCode::from_u16(status).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR),
        layout(title, &content, session, &[]),
        state.tls_enabled,
        vec![],
    )
}

fn map_app_error(err: AppError) -> (u16, String) {
    match err.status() {
        400 => (400, err.client_message()),
        403 => (403, "Your role does not allow this page or action.".into()),
        404 => (404, "That record does not exist or is not visible to you.".into()),
        409 => (409, "That change conflicts with existing data.".into()),
        other => (other, "The request could not be completed.".into()),
    }
}

async fn css(State(state): State<UiState>, headers: HeaderMap) -> Response {
    if !host_ok(&state, &headers) {
        return html_response(
            StatusCode::BAD_REQUEST,
            "Invalid Host header".into(),
            state.tls_enabled,
            vec![],
        );
    }
    let mut response = Response::new(CSS.into());
    *response.status_mut() = StatusCode::OK;
    response.headers_mut().insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("text/css; charset=utf-8"),
    );
    apply_security(response.headers_mut(), state.tls_enabled);
    response
}

async fn current_session(state: &UiState, headers: &HeaderMap) -> Option<Session> {
    let sid = cookie_value(headers)?;
    let mut session = state.sessions.lock().ok()?.get(&sid)?;
    if !state
        .pc
        .store
        .token_still_valid(session.user.token_id, &session.user.role)
        .await
        .unwrap_or(false)
    {
        state.sessions.lock().ok()?.delete(&sid);
        return None;
    }
    let flash = state.sessions.lock().ok()?.take_flash(&sid);
    session.flash = flash;
    Some(session)
}

async fn login_get(State(state): State<UiState>, headers: HeaderMap) -> Response {
    if !host_ok(&state, &headers) {
        return html_response(
            StatusCode::BAD_REQUEST,
            "Invalid Host header".into(),
            state.tls_enabled,
            vec![],
        );
    }
    if current_session(&state, &headers).await.is_some() {
        return redirect("/", None);
    }
    login_page(&state, "", 200)
}

fn login_page(state: &UiState, error: &str, status: u16) -> Response {
    let err = if error.is_empty() {
        String::new()
    } else {
        format!("<p class=\"flash error\" role=\"alert\">{}</p>", escape(error))
    };
    let content = format!(
        "<div class=\"card login\">{err}<p>Sign in with the API access token your operator created with \
         'visittray create-token'.</p>\
         <form method=\"post\" action=\"/login\" autocomplete=\"off\">\
         <label for=\"token\">Access token</label>\
         <input id=\"token\" name=\"token\" type=\"password\" required maxlength=\"512\" autocomplete=\"off\" spellcheck=\"false\">\
         <button type=\"submit\">Sign in</button></form></div>"
    );
    html_response(
        StatusCode::from_u16(status).unwrap_or(StatusCode::OK),
        layout("Sign in", &content, None, &[]),
        state.tls_enabled,
        vec![],
    )
}

async fn login_post(State(state): State<UiState>, headers: HeaderMap, body: Bytes) -> Response {
    if !host_ok(&state, &headers) {
        return html_response(
            StatusCode::BAD_REQUEST,
            "Invalid Host header".into(),
            state.tls_enabled,
            vec![],
        );
    }
    if !same_origin(&headers) {
        return error_page(&state, 403, "Cross-site form submissions are refused.", None);
    }
    let client = "local";
    if !state.limiter.lock().map(|mut l| l.allow(client)).unwrap_or(false) {
        return login_page(&state, "Too many sign-in attempts. Wait a minute and try again.", 429);
    }
    let form = match parse_form(&headers, &body) {
        Ok(f) => f,
        Err((s, m)) => return error_page(&state, s, &m, None),
    };
    let token = form.get("token").map(|s| s.trim()).unwrap_or("");
    let user = if token.is_empty() || token.len() > 512 {
        None
    } else {
        state
            .pc
            .store
            .authenticate(token)
            .await
            .ok()
            .flatten()
            .filter(|p| p.principal_type == "staff")
    };
    let Some(user) = user else {
        return login_page(&state, "Sign-in failed. Check the access token.", 401);
    };
    if let Some(old) = cookie_value(&headers) {
        if let Ok(mut store) = state.sessions.lock() {
            store.delete(&old);
        }
    }
    let session = state.sessions.lock().expect("sessions").create(user);
    redirect("/", Some(cookie_header(&state, &session.sid, None)))
}

async fn logout(State(state): State<UiState>, headers: HeaderMap, body: Bytes) -> Response {
    if !host_ok(&state, &headers) {
        return html_response(
            StatusCode::BAD_REQUEST,
            "Invalid Host header".into(),
            state.tls_enabled,
            vec![],
        );
    }
    let session = current_session(&state, &headers).await;
    let Some(session) = session else {
        return redirect("/login", None);
    };
    if !same_origin(&headers) {
        return error_page(&state, 403, "Cross-site form submissions are refused.", Some(&session));
    }
    let form = match parse_form(&headers, &body) {
        Ok(f) => f,
        Err((s, m)) => return error_page(&state, s, &m, Some(&session)),
    };
    let csrf = form.get("csrf").map(String::as_str).unwrap_or("");
    if csrf.as_bytes().ct_eq(session.csrf.as_bytes()).unwrap_u8() != 1 {
        return error_page(
            &state,
            403,
            "Your form expired or was not sent from this site. Reload and try again.",
            Some(&session),
        );
    }
    state.sessions.lock().expect("sessions").delete(&session.sid);
    redirect("/login", Some(cookie_header(&state, "", Some(0))))
}

struct PageCtx {
    session: Session,
    query: HashMap<String, String>,
    form: HashMap<String, String>,
}

async fn begin(
    state: &UiState,
    headers: &HeaderMap,
    method: Method,
    body: Option<&Bytes>,
    role: &str,
) -> Result<PageCtx, Response> {
    if !host_ok(state, headers) {
        return Err(html_response(
            StatusCode::BAD_REQUEST,
            "Invalid Host header".into(),
            state.tls_enabled,
            vec![],
        ));
    }
    let Some(session) = current_session(state, headers).await else {
        return Err(redirect("/login", None));
    };
    let mut form = HashMap::new();
    if method == Method::POST {
        if !same_origin(headers) {
            return Err(error_page(
                state,
                403,
                "Cross-site form submissions are refused.",
                Some(&session),
            ));
        }
        form = match parse_form(headers, body.unwrap_or(&Bytes::new())) {
            Ok(f) => f,
            Err((s, m)) => return Err(error_page(state, s, &m, Some(&session))),
        };
        let csrf = form.get("csrf").map(String::as_str).unwrap_or("");
        if csrf.as_bytes().ct_eq(session.csrf.as_bytes()).unwrap_u8() != 1 {
            return Err(error_page(
                state,
                403,
                "Your form expired or was not sent from this site. Reload and try again.",
                Some(&session),
            ));
        }
    }
    if !session.user.has(role) {
        return Err(error_page(
            state,
            403,
            "Your role does not allow this page or action.",
            Some(&session),
        ));
    }
    Ok(PageCtx {
        session,
        query: HashMap::new(),
        form,
    })
}

fn page_ok(state: &UiState, ctx: &PageCtx, title: &str, content: &str) -> Response {
    html_response(
        StatusCode::OK,
        layout(title, content, Some(&ctx.session), &ctx.session.flash),
        state.tls_enabled,
        vec![],
    )
}

fn csrf_field(session: &Session) -> String {
    format!(
        "<input type=\"hidden\" name=\"csrf\" value=\"{}\">",
        escape(&session.csrf)
    )
}

fn name_of(p: &Value) -> String {
    ["first_name", "middle_name", "last_name", "suffix"]
        .iter()
        .filter_map(|k| p.get(*k).and_then(|v| v.as_str()).filter(|s| !s.is_empty()))
        .collect::<Vec<_>>()
        .join(" ")
}

async fn people_options(pc: &Visittray, actor: &str, role: &str) -> Result<Vec<(String, String)>, AppError> {
    let rows = pc.search_people(actor, Some(role), "", "", "", &json!("200")).await?;
    Ok(rows
        .iter()
        .map(|p| {
            (
                p["person_id"].to_string(),
                format!("{} (#{})", name_of(p), p["person_id"]),
            )
        })
        .collect())
}

fn select(name: &str, label: &str, options: &[(String, String)], selected: &str) -> String {
    let opts: String = options
        .iter()
        .map(|(v, t)| {
            let sel = if v == selected { " selected" } else { "" };
            format!("<option value=\"{}\"{}>{}</option>", escape(v), sel, escape(t))
        })
        .collect();
    format!(
        "<label for=\"f-{name}\">{}</label><select id=\"f-{name}\" name=\"{name}\">{opts}</select>",
        escape(label)
    )
}

fn text_input(name: &str, label: &str, value: &str, kind: &str, required: bool, maxlength: usize) -> String {
    let req = if required { " required" } else { "" };
    format!(
        "<label for=\"f-{name}\">{}</label><input id=\"f-{name}\" name=\"{name}\" type=\"{kind}\" value=\"{}\" maxlength=\"{maxlength}\"{req}>",
        escape(label),
        escape(value)
    )
}

async fn home(State(state): State<UiState>, headers: HeaderMap) -> Response {
    let ctx = match begin(&state, &headers, Method::GET, None, "read").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    let result = async {
        let open_reviews = state
            .pc
            .list_reviews(&ctx.session.user.actor, "open", &json!("500"))
            .await?
            .len();
        let docs = state
            .pc
            .list_documents(&ctx.session.user.actor, None, None, &json!("500"))
            .await?;
        let pending = docs.iter().filter(|d| d["request"]["status"] == "pending").count();
        let appts = state
            .pc
            .list_appointments(&ctx.session.user.actor, None, None, &json!("1000"))
            .await?
            .len();
        Ok::<_, AppError>((open_reviews, pending, appts))
    }
    .await;
    match result {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok((open_reviews, pending, appts)) => {
            let content = format!(
                "<p>Find patients and providers, see appointments and documents, decide provider document requests and \
                 work the review queue of documents that could not be filed automatically.</p>\
                 <div class=\"stats\">\
                 <div class=\"stat\"><span class=\"value\">{open_reviews}</span><span class=\"label\">Open review items</span> <a href=\"/reviews\">View</a></div>\
                 <div class=\"stat\"><span class=\"value\">{pending}</span><span class=\"label\">Pending provider requests</span> <a href=\"/documents?pending=1\">View</a></div>\
                 <div class=\"stat\"><span class=\"value\">{appts}</span><span class=\"label\">Appointments</span> <a href=\"/appointments\">View</a></div>\
                 <div class=\"stat\"><span class=\"label\">Directory</span> <a href=\"/people\">Search</a></div></div>"
            );
            page_ok(&state, &ctx, "Visittray", &content)
        }
    }
}

async fn people(
    State(state): State<UiState>,
    headers: HeaderMap,
    Query(query): Query<HashMap<String, String>>,
) -> Response {
    let mut ctx = match begin(&state, &headers, Method::GET, None, "read").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    ctx.query = query;
    let role = ctx.query.get("role").cloned().unwrap_or_default();
    if !role.is_empty() && role != "patient" && role != "provider" {
        return error_page(&state, 400, "Unknown role filter.", Some(&ctx.session));
    }
    let first = ctx.query.get("first_name").cloned().unwrap_or_default();
    let last = ctx.query.get("last_name").cloned().unwrap_or_default();
    let mrn = ctx.query.get("mrn").cloned().unwrap_or_default();
    match state
        .pc
        .search_people(
            &ctx.session.user.actor,
            if role.is_empty() { None } else { Some(role.as_str()) },
            &first,
            &last,
            &mrn,
            &json!("100"),
        )
        .await
    {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(rows) => {
            let mut table = String::from("<div class=\"table-wrap\"><table><caption>People (");
            table.push_str(&rows.len().to_string());
            table.push_str(")</caption><thead><tr><th>Name</th><th>Role</th><th>MRN</th><th>Birth date</th><th>City</th><th>Language</th></tr></thead><tbody>");
            if rows.is_empty() {
                table.push_str("<tr><td colspan=\"6\">No records.</td></tr>");
            }
            for p in &rows {
                table.push_str(&format!(
                    "<tr><td><a href=\"/people/{}\">{}</a></td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>",
                    p["person_id"],
                    escape(&name_of(p)),
                    escape(p["role"].as_str().unwrap_or("")),
                    escape(p["medical_record_number"].as_str().unwrap_or("")),
                    escape(p["birth_date"].as_str().unwrap_or("")),
                    escape(p["city"].as_str().unwrap_or("")),
                    escape(p["language"].as_str().unwrap_or("")),
                ));
            }
            table.push_str("</tbody></table></div>");
            let add = if ctx.session.user.has("write") {
                "<p><a href=\"/people/new\">Add person</a></p>"
            } else {
                ""
            };
            let filt = format!(
                "<div class=\"toolbar\"><form method=\"get\" action=\"/people\" role=\"search\">{}{}{}{}<button type=\"submit\">Search</button></form></div>",
                select("role", "Role", &[("".into(), "Any".into()), ("patient".into(), "Patients".into()), ("provider".into(), "Providers".into())], &role),
                text_input("first_name", "First name", &first, "search", false, 100),
                text_input("last_name", "Last name", &last, "search", false, 100),
                text_input("mrn", "Medical record number", &mrn, "search", false, 100),
            );
            page_ok(&state, &ctx, "Directory", &format!("{filt}{add}{table}"))
        }
    }
}

async fn person(State(state): State<UiState>, headers: HeaderMap, Path(person_id): Path<String>) -> Response {
    let ctx = match begin(&state, &headers, Method::GET, None, "read").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    let result = async {
        let id = parse_int_str(&person_id, "person_id", Some(1), None)?;
        let p = state.pc.person(id, &ctx.session.user.actor).await?;
        let key_patient = p["role"] != "provider";
        let (patient_id, provider_id) = if key_patient {
            (Some(id), None)
        } else {
            (None, Some(id))
        };
        let appts = state
            .pc
            .list_appointments(&ctx.session.user.actor, patient_id, provider_id, &json!("200"))
            .await?;
        let docs = state
            .pc
            .list_documents(&ctx.session.user.actor, patient_id, provider_id, &json!("100"))
            .await?;
        Ok::<_, AppError>((p, appts, docs))
    }
    .await;
    match result {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok((p, appts, docs)) => {
            let addr = ["street", "city", "state", "postal_code"]
                .iter()
                .filter_map(|k| p.get(*k).and_then(|v| v.as_str()).filter(|s| !s.is_empty()))
                .collect::<Vec<_>>()
                .join(", ");
            let mut content = format!(
                "<div class=\"card\"><dl><dt>Role</dt><dd>{}</dd><dt>MRN</dt><dd>{}</dd><dt>Birth date</dt><dd>{}</dd>\
                 <dt>Sex</dt><dd>{}</dd><dt>Language</dt><dd>{}</dd><dt>Phone</dt><dd>{}</dd><dt>Address</dt><dd>{}</dd></dl></div>",
                escape(p["role"].as_str().unwrap_or("")),
                escape(p["medical_record_number"].as_str().unwrap_or("")),
                escape(p["birth_date"].as_str().unwrap_or("")),
                escape(p["sex"].as_str().unwrap_or("")),
                escape(p["language"].as_str().unwrap_or("")),
                escape(p["phone"].as_str().unwrap_or("")),
                escape(&addr),
            );
            content.push_str(&appt_table(&appts, "Appointments"));
            content.push_str(&doc_table(&docs, "Documents"));
            page_ok(&state, &ctx, &name_of(&p), &content)
        }
    }
}

async fn person_form(State(state): State<UiState>, headers: HeaderMap) -> Response {
    let ctx = match begin(&state, &headers, Method::GET, None, "write").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    let names = [
        "first_name",
        "middle_name",
        "last_name",
        "suffix",
        "medical_record_number",
        "phone",
        "street",
        "city",
        "state",
        "postal_code",
        "sex",
        "language",
    ];
    let grid: String = names
        .iter()
        .map(|n| {
            let label = if *n == "medical_record_number" {
                "Medical record number (synthetic)"
            } else if *n == "postal_code" {
                "Postal code"
            } else {
                n
            };
            format!(
                "<div>{}</div>",
                text_input(n, label, "", "text", *n == "first_name" || *n == "last_name", 120)
            )
        })
        .collect();
    let inner = format!(
        "{}{}<div class=\"grid2\">{grid}</div>",
        select(
            "role",
            "Role",
            &[
                ("patient".into(), "Patient".into()),
                ("provider".into(), "Provider".into()),
                ("both".into(), "Patient and provider".into())
            ],
            "patient"
        ),
        text_input("birth_date", "Birth date", "", "date", false, 10),
    );
    let content = format!(
        "<div class=\"card\"><form method=\"post\" action=\"/people/new\">{}{inner}<button type=\"submit\">Save person</button></form></div>",
        csrf_field(&ctx.session)
    );
    page_ok(&state, &ctx, "Add person", &content)
}

async fn person_create(State(state): State<UiState>, headers: HeaderMap, body: Bytes) -> Response {
    let ctx = match begin(&state, &headers, Method::POST, Some(&body), "write").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    let allowed = [
        "role",
        "birth_date",
        "first_name",
        "middle_name",
        "last_name",
        "suffix",
        "medical_record_number",
        "phone",
        "street",
        "city",
        "state",
        "postal_code",
        "sex",
        "language",
    ];
    let mut payload = serde_json::Map::new();
    for key in allowed {
        if let Some(v) = ctx.form.get(key) {
            if !v.is_empty() {
                payload.insert(key.into(), json!(v));
            }
        }
    }
    match state
        .pc
        .create_person(&Value::Object(payload), &ctx.session.user.actor)
        .await
    {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(created) => {
            state.sessions.lock().expect("sessions").save_flash(
                &ctx.session.sid,
                vec![("info".into(), format!("Saved {}.", name_of(&created)))],
            );
            redirect(&format!("/people/{}", created["person_id"]), None)
        }
    }
}

fn appt_table(rows: &[Value], caption: &str) -> String {
    let mut table = format!(
        "<div class=\"table-wrap\"><table><caption>{} ({})</caption><thead><tr><th>Appointment</th><th>Starts</th><th>Patient</th><th>Provider</th><th>Remarks</th></tr></thead><tbody>",
        escape(caption),
        rows.len()
    );
    if rows.is_empty() {
        table.push_str("<tr><td colspan=\"5\">No records.</td></tr>");
    }
    for a in rows {
        table.push_str(&format!(
            "<tr><td>{}</td><td>{}</td><td><a href=\"/people/{}\">#{}</a></td><td><a href=\"/people/{}\">#{}</a></td><td>{}</td></tr>",
            escape(a["appointment_id"].as_str().unwrap_or("")),
            escape(a["starts_at"].as_str().unwrap_or("")),
            a["patient_id"],
            a["patient_id"],
            a["provider_id"],
            a["provider_id"],
            escape(a["remarks"].as_str().unwrap_or("")),
        ));
    }
    table.push_str("</tbody></table></div>");
    table
}

fn doc_table(rows: &[Value], caption: &str) -> String {
    let mut table = format!(
        "<div class=\"table-wrap\"><table><caption>{} ({})</caption><thead><tr><th>Document</th><th>Date</th><th>Type</th><th>Summary</th><th>Patient</th><th>Provider</th><th>Provider request</th></tr></thead><tbody>",
        escape(caption),
        rows.len()
    );
    if rows.is_empty() {
        table.push_str("<tr><td colspan=\"7\">No records.</td></tr>");
    }
    for d in rows {
        let req = if d["request"].is_null() {
            String::new()
        } else {
            let status = d["request"]["status"].as_str().unwrap_or("");
            let css = match status {
                "pending" => "warn",
                "approved" => "ok",
                _ => "bad",
            };
            format!("<span class=\"pill {css}\">{}</span>", escape(status))
        };
        table.push_str(&format!(
            "<tr><td><a href=\"/documents/{}\">#{}</a></td><td>{}</td><td>{}</td><td>{}</td><td>#{}</td><td>#{}</td><td>{}</td></tr>",
            d["document_id"],
            d["document_id"],
            escape(&d["created_at"].as_str().unwrap_or("").chars().take(19).collect::<String>().replace('T', " ")),
            escape(d["document_type"].as_str().unwrap_or("")),
            escape(d["summary"].as_str().unwrap_or("")),
            d["patient_id"],
            d["provider_id"],
            req
        ));
    }
    table.push_str("</tbody></table></div>");
    table
}

async fn appointments(
    State(state): State<UiState>,
    headers: HeaderMap,
    Query(query): Query<HashMap<String, String>>,
) -> Response {
    let mut ctx = match begin(&state, &headers, Method::GET, None, "read").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    ctx.query = query;
    let result = async {
        let patient_id = match ctx.query.get("patient_id").map(String::as_str).unwrap_or("") {
            "" => None,
            v => Some(parse_int_str(v, "patient_id", Some(1), None)?),
        };
        let provider_id = match ctx.query.get("provider_id").map(String::as_str).unwrap_or("") {
            "" => None,
            v => Some(parse_int_str(v, "provider_id", Some(1), None)?),
        };
        state
            .pc
            .list_appointments(&ctx.session.user.actor, patient_id, provider_id, &json!("500"))
            .await
    }
    .await;
    match result {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(rows) => {
            let add = if ctx.session.user.has("write") {
                "<p><a href=\"/appointments/new\">New appointment</a></p>"
            } else {
                ""
            };
            page_ok(
                &state,
                &ctx,
                "Appointments",
                &format!("{add}{}", appt_table(&rows, "Appointments")),
            )
        }
    }
}

async fn appointment_form(State(state): State<UiState>, headers: HeaderMap) -> Response {
    let ctx = match begin(&state, &headers, Method::GET, None, "write").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    let patients = people_options(&state.pc, &ctx.session.user.actor, "patient")
        .await
        .unwrap_or_default();
    let providers = people_options(&state.pc, &ctx.session.user.actor, "provider")
        .await
        .unwrap_or_default();
    let inner = format!(
        "{}{}{}{}<label for=\"f-remarks\">Remarks</label><textarea id=\"f-remarks\" name=\"remarks\" maxlength=\"2000\"></textarea>",
        text_input("appointment_id", "Appointment reference", "", "text", true, 64),
        select("patient_id", "Patient", &patients, ""),
        select("provider_id", "Provider", &providers, ""),
        text_input("starts_at", "Starts at", "", "datetime-local", true, 25),
    );
    let content = format!(
        "<div class=\"card\"><form method=\"post\" action=\"/appointments/new\">{}{inner}<button type=\"submit\">Book appointment</button></form></div>",
        csrf_field(&ctx.session)
    );
    page_ok(&state, &ctx, "New appointment", &content)
}

async fn appointment_create(State(state): State<UiState>, headers: HeaderMap, body: Bytes) -> Response {
    let ctx = match begin(&state, &headers, Method::POST, Some(&body), "write").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    let payload = json!({
        "appointment_id": ctx.form.get("appointment_id").cloned().unwrap_or_default(),
        "patient_id": ctx.form.get("patient_id").cloned().unwrap_or_default(),
        "provider_id": ctx.form.get("provider_id").cloned().unwrap_or_default(),
        "starts_at": ctx.form.get("starts_at").cloned().unwrap_or_default(),
        "remarks": ctx.form.get("remarks").cloned().unwrap_or_default(),
    });
    match state.pc.create_appointment(&payload, &ctx.session.user.actor).await {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(created) => {
            state.sessions.lock().expect("sessions").save_flash(
                &ctx.session.sid,
                vec![(
                    "info".into(),
                    format!(
                        "Appointment {} booked.",
                        created["appointment_id"].as_str().unwrap_or("")
                    ),
                )],
            );
            redirect("/appointments", None)
        }
    }
}

async fn documents(
    State(state): State<UiState>,
    headers: HeaderMap,
    Query(query): Query<HashMap<String, String>>,
) -> Response {
    let mut ctx = match begin(&state, &headers, Method::GET, None, "read").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    ctx.query = query;
    let result = async {
        let patient_id = match ctx.query.get("patient_id").map(String::as_str).unwrap_or("") {
            "" => None,
            v => Some(parse_int_str(v, "patient_id", Some(1), None)?),
        };
        let provider_id = match ctx.query.get("provider_id").map(String::as_str).unwrap_or("") {
            "" => None,
            v => Some(parse_int_str(v, "provider_id", Some(1), None)?),
        };
        let mut rows = state
            .pc
            .list_documents(&ctx.session.user.actor, patient_id, provider_id, &json!("200"))
            .await?;
        if ctx.query.get("pending").map(String::as_str) == Some("1") {
            rows.retain(|d| d["request"]["status"] == "pending");
        }
        Ok::<_, AppError>(rows)
    }
    .await;
    match result {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(rows) => {
            let add = if ctx.session.user.has("write") {
                "<p><a href=\"/documents/new\">New document</a></p>"
            } else {
                ""
            };
            page_ok(
                &state,
                &ctx,
                "Documents",
                &format!("{add}{}", doc_table(&rows, "Documents")),
            )
        }
    }
}

async fn document(State(state): State<UiState>, headers: HeaderMap, Path(document_id): Path<String>) -> Response {
    let ctx = match begin(&state, &headers, Method::GET, None, "read").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    let result = async {
        let id = parse_int_str(&document_id, "document_id", Some(1), None)?;
        state.pc.get_document(id, &ctx.session.user.actor).await
    }
    .await;
    match result {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(d) => {
            let mut content = format!(
                "<div class=\"card\"><dl><dt>Type</dt><dd>{}</dd><dt>Summary</dt><dd>{}</dd>\
                 <dt>Patient</dt><dd><a href=\"/people/{}\">#{}</a></dd><dt>Provider</dt><dd><a href=\"/people/{}\">#{}</a></dd>\
                 <dt>Provider request</dt><dd>{}</dd></dl></div>\
                 <h2>Document text</h2><div class=\"card prose\">{}</div>",
                escape(d["document_type"].as_str().unwrap_or("")),
                escape(d["summary"].as_str().unwrap_or("")),
                d["patient_id"],
                d["patient_id"],
                d["provider_id"],
                d["provider_id"],
                escape(d["request"]["status"].as_str().unwrap_or("none")),
                escape(d["text"].as_str().unwrap_or("-")),
            );
            if d["request"]["status"] == "pending" && ctx.session.user.has("write") {
                let providers = people_options(&state.pc, &ctx.session.user.actor, "provider")
                    .await
                    .unwrap_or_default();
                content.push_str(&format!(
                    "<fieldset><legend>Decide provider request</legend><p>Requested by provider #{}.</p>\
                     <form method=\"post\" action=\"/documents/{}/decision\">{}{}{}\
                     <p class=\"check\"><input type=\"checkbox\" id=\"confirm\" name=\"confirm\" value=\"yes\" required> \
                     <label for=\"confirm\">I have reviewed this and confirm the action.</label></p>\
                     <button type=\"submit\">Record decision</button></form></fieldset>",
                    d["request"]["requested_by"],
                    d["document_id"],
                    csrf_field(&ctx.session),
                    select(
                        "decision",
                        "Decision",
                        &[("approved".into(), "Approve".into()), ("rejected".into(), "Reject".into())],
                        "approved"
                    ),
                    select("decided_by", "Deciding provider", &providers, ""),
                ));
            } else if !d["request"].is_null() && d["request"]["status"] != "pending" {
                content.push_str(&format!(
                    "<p class=\"muted\">Decided {} by provider #{} ({}) at {}.</p>",
                    escape(d["request"]["status"].as_str().unwrap_or("")),
                    d["request"]["decided_by"],
                    escape(d["request"]["decided_actor"].as_str().unwrap_or("")),
                    escape(d["request"]["decided_at"].as_str().unwrap_or("")),
                ));
            }
            page_ok(&state, &ctx, &format!("Document #{}", d["document_id"]), &content)
        }
    }
}

async fn document_form(State(state): State<UiState>, headers: HeaderMap) -> Response {
    let ctx = match begin(&state, &headers, Method::GET, None, "write").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    let patients = people_options(&state.pc, &ctx.session.user.actor, "patient")
        .await
        .unwrap_or_default();
    let providers = people_options(&state.pc, &ctx.session.user.actor, "provider")
        .await
        .unwrap_or_default();
    let mut requested = vec![("".into(), "No request".into())];
    requested.append(&mut providers.clone());
    let inner = format!(
        "{}{}{}{}{}{}<label for=\"f-text\">Document text (synthetic)</label><textarea id=\"f-text\" name=\"text\" maxlength=\"200000\"></textarea>",
        select("patient_id", "Patient", &patients, ""),
        select("provider_id", "Provider", &providers, ""),
        text_input("document_type", "Document type", "", "text", true, 64),
        text_input("summary", "Summary", "", "text", false, 2000),
        text_input("referring_provider", "Referring provider", "", "text", false, 200),
        select("requested_by", "Provider request (optional)", &requested, ""),
    );
    let content = format!(
        "<div class=\"card\"><form method=\"post\" action=\"/documents/new\">{}{inner}<button type=\"submit\">File document</button></form></div>",
        csrf_field(&ctx.session)
    );
    page_ok(&state, &ctx, "New document", &content)
}

async fn document_create(State(state): State<UiState>, headers: HeaderMap, body: Bytes) -> Response {
    let ctx = match begin(&state, &headers, Method::POST, Some(&body), "write").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    let mut payload = json!({
        "patient_id": ctx.form.get("patient_id").cloned().unwrap_or_default(),
        "provider_id": ctx.form.get("provider_id").cloned().unwrap_or_default(),
        "document_type": ctx.form.get("document_type").cloned().unwrap_or_default(),
        "summary": ctx.form.get("summary").cloned().unwrap_or_default(),
        "referring_provider": ctx.form.get("referring_provider").cloned().unwrap_or_default(),
        "text": ctx.form.get("text").cloned().unwrap_or_default(),
    });
    if let Some(req) = ctx.form.get("requested_by") {
        if !req.is_empty() {
            payload["requested_by"] = json!(req);
        }
    }
    match state.pc.create_document(&payload, &ctx.session.user.actor).await {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(created) => {
            state
                .sessions
                .lock()
                .expect("sessions")
                .save_flash(&ctx.session.sid, vec![("info".into(), "Document filed.".into())]);
            redirect(&format!("/documents/{}", created["document_id"]), None)
        }
    }
}

async fn document_decide(
    State(state): State<UiState>,
    headers: HeaderMap,
    Path(document_id): Path<String>,
    body: Bytes,
) -> Response {
    let ctx = match begin(&state, &headers, Method::POST, Some(&body), "write").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    if ctx.form.get("confirm").map(String::as_str) != Some("yes") {
        return error_page(
            &state,
            400,
            "Tick the confirmation box to confirm this action.",
            Some(&ctx.session),
        );
    }
    let decision = ctx.form.get("decision").cloned().unwrap_or_default();
    if decision != "approved" && decision != "rejected" {
        return error_page(&state, 400, "Choose approve or reject.", Some(&ctx.session));
    }
    let result = async {
        let id = parse_int_str(&document_id, "document_id", Some(1), None)?;
        let decided_by = parse_int_str(
            ctx.form.get("decided_by").map(String::as_str).unwrap_or(""),
            "decided_by",
            Some(1),
            None,
        )?;
        state
            .pc
            .decide_request(id, &json!(decision), decided_by, &ctx.session.user.actor)
            .await
    }
    .await;
    match result {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(_) => {
            state.sessions.lock().expect("sessions").save_flash(
                &ctx.session.sid,
                vec![("info".into(), format!("Provider request {decision}."))],
            );
            redirect(&format!("/documents/{document_id}"), None)
        }
    }
}

async fn reviews(
    State(state): State<UiState>,
    headers: HeaderMap,
    Query(query): Query<HashMap<String, String>>,
) -> Response {
    let mut ctx = match begin(&state, &headers, Method::GET, None, "read").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    ctx.query = query;
    let status = ctx.query.get("status").cloned().unwrap_or_else(|| "open".into());
    if status != "open" && status != "resolved" {
        return error_page(&state, 400, "Unknown review status.", Some(&ctx.session));
    }
    match state
        .pc
        .list_reviews(&ctx.session.user.actor, &status, &json!("200"))
        .await
    {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(rows) => {
            let mut table = format!(
                "<div class=\"table-wrap\"><table><caption>{} items ({})</caption><thead><tr><th>Item</th><th>Document date</th><th>Type</th><th>Patient</th><th>Provider</th><th>Why it needs review</th></tr></thead><tbody>",
                escape(&{
                    let mut s = status.clone();
                    if let Some(c) = s.get_mut(0..1) {
                        c.make_ascii_uppercase();
                    }
                    s
                }),
                rows.len()
            );
            if rows.is_empty() {
                table.push_str("<tr><td colspan=\"6\">No records.</td></tr>");
            }
            for r in &rows {
                table.push_str(&format!(
                    "<tr><td><a href=\"/reviews/{}\">#{}</a></td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>",
                    r["review_id"],
                    r["review_id"],
                    escape(r["document_date"].as_str().unwrap_or("")),
                    escape(r["document_type"].as_str().unwrap_or("")),
                    escape(r["patient_name"].as_str().unwrap_or("")),
                    escape(r["provider_name"].as_str().unwrap_or("")),
                    escape(r["failure_reason"].as_str().unwrap_or("")),
                ));
            }
            table.push_str("</tbody></table></div>");
            let add = if ctx.session.user.has("write") {
                "<p><a href=\"/reviews/new\">Add review item</a></p>"
            } else {
                ""
            };
            page_ok(&state, &ctx, "Review queue", &format!("{add}{table}"))
        }
    }
}

async fn review(State(state): State<UiState>, headers: HeaderMap, Path(review_id): Path<String>) -> Response {
    let ctx = match begin(&state, &headers, Method::GET, None, "read").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    let result = async {
        let id = parse_int_str(&review_id, "review_id", Some(1), None)?;
        state.pc.get_review(id, &ctx.session.user.actor).await
    }
    .await;
    match result {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(r) => {
            let mut content = format!(
                "<div class=\"card\"><dl><dt>Status</dt><dd>{}</dd><dt>Why it needs review</dt><dd>{}</dd>\
                 <dt>Document type</dt><dd>{}</dd><dt>Patient name</dt><dd>{}</dd><dt>Summary</dt><dd>{}</dd></dl></div>\
                 <h2>Document text</h2><div class=\"card prose\">{}</div>",
                escape(r["status"].as_str().unwrap_or("")),
                escape(r["failure_reason"].as_str().unwrap_or("")),
                escape(r["document_type"].as_str().unwrap_or("")),
                escape(r["patient_name"].as_str().unwrap_or("")),
                escape(r["summary"].as_str().unwrap_or("")),
                escape(r["text"].as_str().unwrap_or("-")),
            );
            if r["status"] == "open" && ctx.session.user.has("write") {
                content.push_str(&format!(
                    "<fieldset><legend>Resolve</legend><p>Mark this item resolved once the document has been filed or discarded.</p>\
                     <form method=\"post\" action=\"/reviews/{}/resolve\">{}<p class=\"check\"><input type=\"checkbox\" name=\"confirm\" value=\"yes\" required> \
                     <label>I have reviewed this and confirm the action.</label></p><button type=\"submit\">Mark resolved</button></form></fieldset>",
                    r["review_id"],
                    csrf_field(&ctx.session)
                ));
            }
            page_ok(&state, &ctx, &format!("Review item #{}", r["review_id"]), &content)
        }
    }
}

async fn review_form(State(state): State<UiState>, headers: HeaderMap) -> Response {
    let ctx = match begin(&state, &headers, Method::GET, None, "write").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    let names = [
        "failure_reason",
        "document_type",
        "document_date",
        "patient_name",
        "patient_mrn",
        "provider_name",
        "referred_provider",
        "summary",
    ];
    let inner: String = names
        .iter()
        .map(|n| {
            text_input(
                n,
                n,
                "",
                if *n == "document_date" {
                    "datetime-local"
                } else {
                    "text"
                },
                false,
                2000,
            )
        })
        .collect();
    let content = format!(
        "<div class=\"card\"><form method=\"post\" action=\"/reviews/new\">{}{inner}\
         <label for=\"f-text\">Document text (synthetic)</label><textarea id=\"f-text\" name=\"text\" maxlength=\"200000\"></textarea>\
         <button type=\"submit\">Add to queue</button></form></div>",
        csrf_field(&ctx.session)
    );
    page_ok(&state, &ctx, "Add review item", &content)
}

async fn review_create(State(state): State<UiState>, headers: HeaderMap, body: Bytes) -> Response {
    let ctx = match begin(&state, &headers, Method::POST, Some(&body), "write").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    let names = [
        "failure_reason",
        "document_type",
        "document_date",
        "patient_name",
        "patient_mrn",
        "provider_name",
        "referred_provider",
        "summary",
        "text",
    ];
    let mut payload = serde_json::Map::new();
    for key in names {
        if let Some(v) = ctx.form.get(key) {
            if !v.is_empty() {
                payload.insert(key.into(), json!(v));
            }
        }
    }
    match state
        .pc
        .add_review(&Value::Object(payload), &ctx.session.user.actor)
        .await
    {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(created) => {
            state
                .sessions
                .lock()
                .expect("sessions")
                .save_flash(&ctx.session.sid, vec![("info".into(), "Review item added.".into())]);
            redirect(&format!("/reviews/{}", created["review_id"]), None)
        }
    }
}

async fn review_resolve(
    State(state): State<UiState>,
    headers: HeaderMap,
    Path(review_id): Path<String>,
    body: Bytes,
) -> Response {
    let ctx = match begin(&state, &headers, Method::POST, Some(&body), "write").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    if ctx.form.get("confirm").map(String::as_str) != Some("yes") {
        return error_page(
            &state,
            400,
            "Tick the confirmation box to confirm this action.",
            Some(&ctx.session),
        );
    }
    let result = async {
        let id = parse_int_str(&review_id, "review_id", Some(1), None)?;
        state.pc.resolve_review(id, &ctx.session.user.actor).await
    }
    .await;
    match result {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(_) => {
            state.sessions.lock().expect("sessions").save_flash(
                &ctx.session.sid,
                vec![("info".into(), format!("Review item #{review_id} resolved."))],
            );
            redirect("/reviews", None)
        }
    }
}

async fn audit(State(state): State<UiState>, headers: HeaderMap) -> Response {
    let ctx = match begin(&state, &headers, Method::GET, None, "admin").await {
        Ok(c) => c,
        Err(r) => return r,
    };
    match state.pc.store.audit_events(None, None, &json!("200")).await {
        Err(e) => {
            let (s, m) = map_app_error(e);
            error_page(&state, s, &m, Some(&ctx.session))
        }
        Ok(events) => {
            let mut table = String::from(
                "<div class=\"table-wrap\"><table><caption>Most recent 200 events</caption><thead><tr><th>When (UTC)</th><th>Actor</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead><tbody>",
            );
            for e in events {
                table.push_str(&format!(
                    "<tr><td>{}</td><td>{}</td><td>{}</td><td>{} {}</td><td>{}</td></tr>",
                    escape(e["created_at"].as_str().unwrap_or("")),
                    escape(e["actor"].as_str().unwrap_or("")),
                    escape(e["action"].as_str().unwrap_or("")),
                    escape(e["entity_type"].as_str().unwrap_or("")),
                    escape(e["entity_id"].as_str().unwrap_or("")),
                    escape(&e["details"].to_string()),
                ));
            }
            table.push_str("</tbody></table></div>");
            page_ok(&state, &ctx, "Audit trail", &table)
        }
    }
}

async fn ui_fallback(State(state): State<UiState>, headers: HeaderMap, method: Method, uri: Uri) -> Response {
    if !host_ok(&state, &headers) {
        return html_response(
            StatusCode::BAD_REQUEST,
            "Invalid Host header".into(),
            state.tls_enabled,
            vec![],
        );
    }
    let session = current_session(&state, &headers).await;
    if session.is_none() && uri.path() != "/login" {
        return redirect("/login", None);
    }
    if method != Method::GET && method != Method::POST && method != Method::HEAD {
        return error_page(&state, 405, "That action is not available here.", session.as_ref());
    }
    error_page(&state, 404, "That page does not exist.", session.as_ref())
}

pub fn new_state(pc: Arc<Visittray>, tls_enabled: bool, allowed_hosts: Vec<String>) -> UiState {
    UiState {
        pc,
        sessions: Arc::new(Mutex::new(SessionStore::new())),
        limiter: Arc::new(Mutex::new(RateLimiter::new())),
        tls_enabled,
        allowed_hosts,
    }
}
