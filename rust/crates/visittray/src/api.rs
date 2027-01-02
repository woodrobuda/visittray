// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! JSON API routes matching `visittray.api` and `core.JSONHandler`.

use std::collections::HashMap;
use std::sync::Arc;

use axum::body::Bytes;
use axum::extract::{Path, Query, State};
use axum::http::{header, HeaderMap, HeaderValue, Method, StatusCode, Uri};
use axum::response::Response;
use axum::routing::{get, post};
use axum::Router;
use serde_json::{json, Value};
use tower_http::limit::RequestBodyLimitLayer;

use crate::error::AppError;
use crate::parse::{parse_int, parse_int_str};
use crate::service::Visittray;
use crate::store::{Principal, MAX_BODY_BYTES};

#[derive(Clone)]
pub struct ApiState {
    pub pc: Arc<Visittray>,
    pub tls_enabled: bool,
}

pub fn router(state: ApiState) -> Router {
    Router::new()
        .route("/health", get(health))
        .route("/auth/enroll", post(enroll))
        .route("/auth/refresh", post(refresh_session))
        .route("/auth/logout", post(logout))
        .route("/me", get(me))
        .route("/admin/enrollments", post(create_enrollment))
        .route("/people", get(search_people).post(create_person))
        .route("/people/:person_id", get(get_person))
        .route("/specializations", post(add_specialization))
        .route("/providers/:person_id/specializations", post(assign_specialization))
        .route("/appointments", get(list_appointments).post(create_appointment))
        .route("/documents", get(list_documents).post(create_document))
        .route("/documents/:document_id", get(get_document))
        .route("/documents/:document_id/request-decision", post(decide))
        .route("/documents/:document_id/read-events", post(record_read_event))
        .route("/documents/:document_id/release", post(release_document))
        .route("/patients/:patient_id/engagement", get(engagement))
        .route("/learning", get(list_learning))
        .route("/learning/:item_id", get(get_learning))
        .route("/learning/:item_id/read-events", post(learning_read))
        .route("/notifications", get(list_notifications))
        .route("/notifications/:notification_id/ack", post(ack_notification))
        .route("/integrations/documents", post(ingest_document))
        .route(
            "/integrations/learning-items/:external_ref",
            axum::routing::put(put_learning),
        )
        .route("/integrations/care-team", axum::routing::put(put_care_team))
        .route("/integrations/identity-map", axum::routing::put(put_identity))
        .route("/integrations/events", get(poll_events))
        .route("/reviews", get(list_reviews).post(add_review))
        .route("/reviews/:review_id", get(get_review))
        .route("/reviews/:review_id/resolve", post(resolve_review))
        .route("/audit", get(audit))
        .fallback(fallback)
        .layer(RequestBodyLimitLayer::new(MAX_BODY_BYTES))
        .with_state(state)
}

async fn health() -> Response {
    json_response(StatusCode::OK, json!({"status": "ok"}), false, None)
}

async fn fallback(method: Method, uri: Uri) -> Response {
    let path = uri.path();
    if known_path(path) {
        let allow = allowed_methods(path);
        return json_response(
            StatusCode::METHOD_NOT_ALLOWED,
            json!({"error": "method not allowed"}),
            false,
            Some(("Allow", allow)),
        );
    }
    let _ = method;
    json_response(StatusCode::NOT_FOUND, json!({"error": "route not found"}), false, None)
}

fn known_path(path: &str) -> bool {
    path == "/health"
        || path.starts_with("/auth/")
        || path == "/me"
        || path.starts_with("/admin/")
        || path == "/people"
        || path.starts_with("/people/")
        || path == "/specializations"
        || path.starts_with("/providers/")
        || path == "/appointments"
        || path == "/documents"
        || path.starts_with("/documents/")
        || path.starts_with("/patients/")
        || path == "/learning"
        || path.starts_with("/learning/")
        || path == "/notifications"
        || path.starts_with("/notifications/")
        || path.starts_with("/integrations/")
        || path == "/reviews"
        || path.starts_with("/reviews/")
        || path == "/audit"
}

fn allowed_methods(path: &str) -> &'static str {
    match path {
        "/health" | "/audit" | "/me" => "GET",
        "/people" | "/appointments" | "/documents" | "/reviews" => "GET, POST",
        "/specializations" | "/auth/enroll" | "/auth/refresh" | "/auth/logout" | "/admin/enrollments" => "POST",
        p if p.starts_with("/people/") => "GET",
        p if p.contains("/request-decision")
            || p.ends_with("/resolve")
            || p.ends_with("/specializations")
            || p.ends_with("/read-events") =>
        {
            "POST"
        }
        p if p.starts_with("/patients/") => "GET",
        p if p.starts_with("/documents/") || p.starts_with("/reviews/") => "GET",
        _ => "GET, POST",
    }
}

fn json_response(status: StatusCode, body: Value, tls: bool, extra: Option<(&str, &str)>) -> Response {
    let raw = if status == StatusCode::NO_CONTENT {
        Vec::new()
    } else {
        serde_json::to_vec(&body).unwrap_or_else(|_| b"{\"error\":\"internal server error\"}".to_vec())
    };
    let mut response = Response::new(raw.into());
    *response.status_mut() = status;
    let headers = response.headers_mut();
    headers.insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("application/json; charset=utf-8"),
    );
    headers.insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
    headers.insert(header::X_CONTENT_TYPE_OPTIONS, HeaderValue::from_static("nosniff"));
    headers.insert(header::X_FRAME_OPTIONS, HeaderValue::from_static("DENY"));
    headers.insert(
        header::CONTENT_SECURITY_POLICY,
        HeaderValue::from_static("default-src 'none'; frame-ancestors 'none'"),
    );
    headers.insert(header::REFERRER_POLICY, HeaderValue::from_static("no-referrer"));
    if tls {
        headers.insert(
            header::STRICT_TRANSPORT_SECURITY,
            HeaderValue::from_static("max-age=31536000"),
        );
    }
    if status == StatusCode::UNAUTHORIZED {
        headers.insert(header::WWW_AUTHENTICATE, HeaderValue::from_static("Bearer"));
    }
    if let Some((k, v)) = extra {
        if let (Ok(name), Ok(val)) = (k.parse::<header::HeaderName>(), HeaderValue::from_str(v)) {
            headers.insert(name, val);
        }
    }
    response
}

fn map_error(err: AppError, tls: bool) -> Response {
    json_response(
        StatusCode::from_u16(err.status()).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR),
        json!({"error": err.client_message()}),
        tls,
        None,
    )
}

async fn principal(state: &ApiState, headers: &HeaderMap) -> Result<Principal, AppError> {
    let header = headers
        .get(header::AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
        .unwrap_or("");
    if !header.starts_with("Bearer ") {
        return Err(AppError::Unauthorized);
    }
    match state.pc.store.authenticate(header[7..].trim()).await? {
        Some(p) => Ok(p),
        None => Err(AppError::Unauthorized),
    }
}

fn read_json(body: &Bytes) -> Result<Value, AppError> {
    if body.is_empty() {
        return Ok(json!({}));
    }
    if body.len() > MAX_BODY_BYTES {
        return Err(AppError::PayloadTooLarge(crate::error::PayloadTooLarge));
    }
    let data: Value = serde_json::from_slice(body).map_err(|_| AppError::bad("body must be valid JSON"))?;
    if !data.is_object() {
        return Err(AppError::bad("body must be a JSON object"));
    }
    Ok(data)
}

fn opt_id(query: &HashMap<String, String>, key: &str) -> Result<Option<i64>, AppError> {
    match query.get(key) {
        Some(v) if !v.is_empty() => Ok(Some(parse_int_str(v, key, Some(1), None)?)),
        _ => Ok(None),
    }
}

fn path_id(raw: &str, key: &str) -> Result<i64, AppError> {
    if raw.is_empty() || raw.len() > 12 || !raw.chars().all(|c| c.is_ascii_digit()) {
        return Err(AppError::bad(format!("{key} must be an integer")));
    }
    parse_int_str(raw, key, Some(1), None)
}

fn staff_only(p: &Principal) -> Result<(), AppError> {
    p.require_staff()
}

async fn deny_person(state: &ApiState, p: &Principal, person_id: i64) -> Result<(), AppError> {
    if p.is_patient() && p.subject_person_id != Some(person_id) {
        state
            .pc
            .store
            .audit(
                &p.actor,
                "access_denied",
                "person",
                Some(person_id.to_string()),
                Some(json!({"principal_type": p.principal_type, "token_id": p.token_id})),
            )
            .await?;
        return Err(AppError::not_found(format!("No person found for id {person_id}")));
    }
    Ok(())
}

async fn deny_document(state: &ApiState, p: &Principal, document_id: i64) -> Result<(), AppError> {
    let owner = state.pc.document_owner(document_id).await?;
    let visible = state.pc.document_visibility(document_id).await.unwrap_or_default();
    if p.is_patient() && (p.subject_person_id != Some(owner) || visible != "patient") {
        state
            .pc
            .store
            .audit(
                &p.actor,
                "access_denied",
                "document",
                Some(document_id.to_string()),
                Some(json!({"principal_type": p.principal_type, "token_id": p.token_id})),
            )
            .await?;
        return Err(AppError::not_found(format!("No document found for id {document_id}")));
    }
    Ok(())
}

async fn enroll(State(state): State<ApiState>, body: Bytes) -> Response {
    let parsed = match read_json(&body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    match state
        .pc
        .enroll(
            parsed.get("code").unwrap_or(&Value::Null),
            parsed.get("device_label").unwrap_or(&json!("")),
        )
        .await
    {
        Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn refresh_session(State(state): State<ApiState>, body: Bytes) -> Response {
    let parsed = match read_json(&body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    match state
        .pc
        .refresh_session(parsed.get("refresh_token").unwrap_or(&Value::Null))
        .await
    {
        Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn logout(State(state): State<ApiState>, headers: HeaderMap) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    match state.pc.logout(&p.chain_id, &p.actor).await {
        Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn me(State(state): State<ApiState>, headers: HeaderMap) -> Response {
    match principal(&state, &headers).await {
        Ok(p) => json_response(StatusCode::OK, Visittray::me(&p), state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn create_enrollment(State(state): State<ApiState>, headers: HeaderMap, body: Bytes) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("admin").and_then(|_| staff_only(&p)) {
        return map_error(e, state.tls_enabled);
    }
    let parsed = match read_json(&body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    let result = async {
        let person_id = parse_int(
            parsed.get("person_id").unwrap_or(&Value::Null),
            "person_id",
            Some(1),
            None,
        )?;
        let ttl = parsed.get("ttl_hours").and_then(|v| v.as_i64());
        state.pc.create_enrollment(person_id, &p.actor, ttl).await
    }
    .await;
    match result {
        Ok(v) => json_response(StatusCode::CREATED, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn search_people(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Query(query): Query<HashMap<String, String>>,
) -> Response {
    match principal(&state, &headers).await {
        Err(e) => map_error(e, state.tls_enabled),
        Ok(p) => match p.require("read") {
            Err(e) => map_error(e, state.tls_enabled),
            Ok(()) => {
                if p.is_patient() {
                    return match state.pc.person(p.subject_person_id.unwrap_or(0), &p.actor).await {
                        Ok(person) => json_response(StatusCode::OK, json!([person]), state.tls_enabled, None),
                        Err(e) => map_error(e, state.tls_enabled),
                    };
                }
                let limit = json!(query.get("limit").map(String::as_str).unwrap_or("50"));
                match state
                    .pc
                    .search_people(
                        &p.actor,
                        query.get("role").map(String::as_str).filter(|s| !s.is_empty()),
                        query.get("first_name").map(String::as_str).unwrap_or(""),
                        query.get("last_name").map(String::as_str).unwrap_or(""),
                        query.get("mrn").map(String::as_str).unwrap_or(""),
                        &limit,
                    )
                    .await
                {
                    Ok(rows) => json_response(StatusCode::OK, json!(rows), state.tls_enabled, None),
                    Err(e) => map_error(e, state.tls_enabled),
                }
            }
        },
    }
}

async fn get_person(State(state): State<ApiState>, headers: HeaderMap, Path(person_id): Path<String>) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("read") {
        return map_error(e, state.tls_enabled);
    }
    match path_id(&person_id, "person_id") {
        Err(e) => map_error(e, state.tls_enabled),
        Ok(id) => match deny_person(&state, &p, id).await {
            Err(e) => map_error(e, state.tls_enabled),
            Ok(()) => match state.pc.person(id, &p.actor).await {
                Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
                Err(e) => map_error(e, state.tls_enabled),
            },
        },
    }
}

async fn create_person(State(state): State<ApiState>, headers: HeaderMap, body: Bytes) -> Response {
    authed_write(
        &state,
        &headers,
        &body,
        |pc, actor, body| async move { pc.create_person(&body, &actor).await },
        201,
    )
    .await
}

async fn authed_write<F, Fut>(state: &ApiState, headers: &HeaderMap, body: &Bytes, f: F, status: u16) -> Response
where
    F: FnOnce(Arc<Visittray>, String, Value) -> Fut,
    Fut: std::future::Future<Output = Result<Value, AppError>>,
{
    let p = match principal(state, headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("write").and_then(|_| staff_only(&p)) {
        return map_error(e, state.tls_enabled);
    }
    let parsed = match read_json(body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    match f(state.pc.clone(), p.actor, parsed).await {
        Ok(v) => json_response(
            StatusCode::from_u16(status).unwrap_or(StatusCode::OK),
            v,
            state.tls_enabled,
            None,
        ),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn add_specialization(State(state): State<ApiState>, headers: HeaderMap, body: Bytes) -> Response {
    authed_write(
        &state,
        &headers,
        &body,
        |pc, actor, body| async move {
            pc.add_specialization(
                body.get("short_name").unwrap_or(&Value::Null),
                body.get("description").unwrap_or(&json!("")),
                &actor,
            )
            .await
        },
        201,
    )
    .await
}

async fn assign_specialization(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Path(person_id): Path<String>,
    body: Bytes,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("write").and_then(|_| staff_only(&p)) {
        return map_error(e, state.tls_enabled);
    }
    let parsed = match read_json(&body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    let result = async {
        let id = path_id(&person_id, "person_id")?;
        let spec = parse_int(
            parsed.get("specialization_id").unwrap_or(&Value::Null),
            "specialization_id",
            Some(1),
            None,
        )?;
        state.pc.assign_specialization(id, spec, &p.actor).await
    }
    .await;
    match result {
        Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn list_appointments(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Query(query): Query<HashMap<String, String>>,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("read") {
        return map_error(e, state.tls_enabled);
    }
    let result = async {
        let patient_id = if p.is_patient() {
            p.subject_person_id
        } else {
            opt_id(&query, "patient_id")?
        };
        let provider_id = if p.is_patient() {
            None
        } else {
            opt_id(&query, "provider_id")?
        };
        let limit = json!(query.get("limit").map(String::as_str).unwrap_or("500"));
        state
            .pc
            .list_appointments(&p.actor, patient_id, provider_id, &limit)
            .await
    }
    .await;
    match result {
        Ok(v) => json_response(StatusCode::OK, json!(v), state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn create_appointment(State(state): State<ApiState>, headers: HeaderMap, body: Bytes) -> Response {
    authed_write(
        &state,
        &headers,
        &body,
        |pc, actor, body| async move { pc.create_appointment(&body, &actor).await },
        201,
    )
    .await
}

async fn list_documents(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Query(query): Query<HashMap<String, String>>,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("read") {
        return map_error(e, state.tls_enabled);
    }
    let result = async {
        let patient_id = if p.is_patient() {
            p.subject_person_id
        } else {
            opt_id(&query, "patient_id")?
        };
        let provider_id = if p.is_patient() {
            None
        } else {
            opt_id(&query, "provider_id")?
        };
        let limit = json!(query.get("limit").map(String::as_str).unwrap_or("100"));
        state
            .pc
            .list_documents_filtered(&p.actor, patient_id, provider_id, &limit, p.is_patient())
            .await
    }
    .await;
    match result {
        Ok(v) => json_response(StatusCode::OK, json!(v), state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn get_document(State(state): State<ApiState>, headers: HeaderMap, Path(document_id): Path<String>) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("read") {
        return map_error(e, state.tls_enabled);
    }
    match path_id(&document_id, "document_id") {
        Err(e) => map_error(e, state.tls_enabled),
        Ok(id) => match deny_document(&state, &p, id).await {
            Err(e) => map_error(e, state.tls_enabled),
            Ok(()) => match state.pc.get_document(id, &p.actor).await {
                Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
                Err(e) => map_error(e, state.tls_enabled),
            },
        },
    }
}

async fn create_document(State(state): State<ApiState>, headers: HeaderMap, body: Bytes) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("write") {
        return map_error(e, state.tls_enabled);
    }
    let mut parsed = match read_json(&body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if p.is_patient() {
        if let Some(obj) = parsed.as_object_mut() {
            obj.insert("patient_id".into(), json!(p.subject_person_id));
        }
        let doc_type = parsed.get("document_type").and_then(|v| v.as_str()).unwrap_or("");
        if doc_type != "patient-message" && doc_type != "patient-check-in" {
            return map_error(
                AppError::forbidden("patients may only create patient-message or patient-check-in documents"),
                state.tls_enabled,
            );
        }
    } else if let Err(e) = staff_only(&p) {
        return map_error(e, state.tls_enabled);
    }
    match state.pc.create_document(&parsed, &p.actor).await {
        Ok(v) => json_response(StatusCode::CREATED, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn record_read_event(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Path(document_id): Path<String>,
    body: Bytes,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("write").and_then(|_| p.require_patient()) {
        return map_error(e, state.tls_enabled);
    }
    let parsed = match read_json(&body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    let result = async {
        let id = path_id(&document_id, "document_id")?;
        deny_document(&state, &p, id).await?;
        state
            .pc
            .record_read_event(id, p.subject_person_id.unwrap_or(0), &parsed, &p.actor)
            .await
    }
    .await;
    match result {
        Ok(v) => json_response(StatusCode::ACCEPTED, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn engagement(State(state): State<ApiState>, headers: HeaderMap, Path(patient_id): Path<String>) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("read").and_then(|_| staff_only(&p)) {
        return map_error(e, state.tls_enabled);
    }
    match path_id(&patient_id, "patient_id") {
        Err(e) => map_error(e, state.tls_enabled),
        Ok(id) => match state.pc.engagement(id, &p.actor).await {
            Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
            Err(e) => map_error(e, state.tls_enabled),
        },
    }
}

async fn decide(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Path(document_id): Path<String>,
    body: Bytes,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("write").and_then(|_| staff_only(&p)) {
        return map_error(e, state.tls_enabled);
    }
    let parsed = match read_json(&body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    let result = async {
        let id = path_id(&document_id, "document_id")?;
        let decided_by = parse_int(
            parsed.get("decided_by").unwrap_or(&Value::Null),
            "decided_by",
            Some(1),
            None,
        )?;
        state
            .pc
            .decide_request(id, parsed.get("decision").unwrap_or(&Value::Null), decided_by, &p.actor)
            .await
    }
    .await;
    match result {
        Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn list_reviews(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Query(query): Query<HashMap<String, String>>,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("read").and_then(|_| staff_only(&p)) {
        return map_error(e, state.tls_enabled);
    }
    let status = query.get("status").map(String::as_str).unwrap_or("open");
    let limit = json!(query.get("limit").map(String::as_str).unwrap_or("100"));
    match state.pc.list_reviews(&p.actor, status, &limit).await {
        Ok(v) => json_response(StatusCode::OK, json!(v), state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn get_review(State(state): State<ApiState>, headers: HeaderMap, Path(review_id): Path<String>) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("read").and_then(|_| staff_only(&p)) {
        return map_error(e, state.tls_enabled);
    }
    match path_id(&review_id, "review_id") {
        Err(e) => map_error(e, state.tls_enabled),
        Ok(id) => match state.pc.get_review(id, &p.actor).await {
            Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
            Err(e) => map_error(e, state.tls_enabled),
        },
    }
}

async fn add_review(State(state): State<ApiState>, headers: HeaderMap, body: Bytes) -> Response {
    authed_write(
        &state,
        &headers,
        &body,
        |pc, actor, body| async move { pc.add_review(&body, &actor).await },
        201,
    )
    .await
}

async fn resolve_review(State(state): State<ApiState>, headers: HeaderMap, Path(review_id): Path<String>) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("write").and_then(|_| staff_only(&p)) {
        return map_error(e, state.tls_enabled);
    }
    match path_id(&review_id, "review_id") {
        Err(e) => map_error(e, state.tls_enabled),
        Ok(id) => match state.pc.resolve_review(id, &p.actor).await {
            Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
            Err(e) => map_error(e, state.tls_enabled),
        },
    }
}

async fn audit(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Query(query): Query<HashMap<String, String>>,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("admin").and_then(|_| staff_only(&p)) {
        return map_error(e, state.tls_enabled);
    }
    let limit = json!(query.get("limit").map(String::as_str).unwrap_or("100"));
    match state
        .pc
        .store
        .audit_events(
            query.get("entity_type").map(String::as_str).filter(|s| !s.is_empty()),
            query.get("entity_id").map(String::as_str).filter(|s| !s.is_empty()),
            &limit,
        )
        .await
    {
        Ok(v) => json_response(StatusCode::OK, json!(v), state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

fn require_service(p: &Principal, scope: &str) -> Result<(), AppError> {
    if p.principal_type == "service" && p.scopes.split_whitespace().any(|s| s == scope) {
        Ok(())
    } else {
        Err(AppError::forbidden("service scope required"))
    }
}

async fn release_document(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Path(document_id): Path<String>,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("write").and_then(|_| staff_only(&p)) {
        return map_error(e, state.tls_enabled);
    }
    match path_id(&document_id, "document_id") {
        Err(e) => map_error(e, state.tls_enabled),
        Ok(id) => match state.pc.release_document(id, &p.actor).await {
            Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
            Err(e) => map_error(e, state.tls_enabled),
        },
    }
}

async fn list_learning(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Query(query): Query<HashMap<String, String>>,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require("read") {
        return map_error(e, state.tls_enabled);
    }
    let patient_id = if p.is_patient() {
        p.subject_person_id
    } else {
        opt_id(&query, "patient_id").ok().flatten()
    };
    match state.pc.list_learning(patient_id, &p.actor).await {
        Ok(v) => json_response(StatusCode::OK, json!(v), state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn get_learning(State(state): State<ApiState>, headers: HeaderMap, Path(item_id): Path<String>) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    match path_id(&item_id, "item_id") {
        Err(e) => map_error(e, state.tls_enabled),
        Ok(id) => match state
            .pc
            .get_learning(id, &p.actor, if p.is_patient() { p.subject_person_id } else { None })
            .await
        {
            Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
            Err(e) => map_error(e, state.tls_enabled),
        },
    }
}

async fn learning_read(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Path(item_id): Path<String>,
    body: Bytes,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require_patient() {
        return map_error(e, state.tls_enabled);
    }
    let parsed = match read_json(&body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    match path_id(&item_id, "item_id") {
        Err(e) => map_error(e, state.tls_enabled),
        Ok(id) => match state
            .pc
            .record_learning_read(id, p.subject_person_id.unwrap_or(0), &parsed, &p.actor)
            .await
        {
            Ok(v) => json_response(StatusCode::ACCEPTED, v, state.tls_enabled, None),
            Err(e) => map_error(e, state.tls_enabled),
        },
    }
}

async fn list_notifications(State(state): State<ApiState>, headers: HeaderMap) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require_patient() {
        return map_error(e, state.tls_enabled);
    }
    match state
        .pc
        .list_notifications(p.subject_person_id.unwrap_or(0), &p.actor)
        .await
    {
        Ok(v) => json_response(StatusCode::OK, json!(v), state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn ack_notification(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Path(notification_id): Path<String>,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = p.require_patient() {
        return map_error(e, state.tls_enabled);
    }
    match path_id(&notification_id, "notification_id") {
        Err(e) => map_error(e, state.tls_enabled),
        Ok(id) => match state
            .pc
            .ack_notification(id, p.subject_person_id.unwrap_or(0), &p.actor)
            .await
        {
            Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
            Err(e) => map_error(e, state.tls_enabled),
        },
    }
}

async fn ingest_document(State(state): State<ApiState>, headers: HeaderMap, body: Bytes) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = require_service(&p, "documents.write") {
        return map_error(e, state.tls_enabled);
    }
    let parsed = match read_json(&body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    match state.pc.ingest_release(&parsed, &p.actor).await {
        Ok(v) => json_response(StatusCode::CREATED, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn put_learning(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Path(external_ref): Path<String>,
    body: Bytes,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = require_service(&p, "learning.write") {
        return map_error(e, state.tls_enabled);
    }
    let parsed = match read_json(&body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    match state.pc.put_learning_item(&external_ref, &parsed, &p.actor).await {
        Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn put_care_team(State(state): State<ApiState>, headers: HeaderMap, body: Bytes) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = require_service(&p, "care_team.write") {
        return map_error(e, state.tls_enabled);
    }
    let parsed = match read_json(&body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    match state.pc.put_care_team(&parsed, &p.actor).await {
        Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn put_identity(State(state): State<ApiState>, headers: HeaderMap, body: Bytes) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = require_service(&p, "people.write") {
        return map_error(e, state.tls_enabled);
    }
    let parsed = match read_json(&body) {
        Ok(v) => v,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    match state
        .pc
        .put_identity(
            parsed.get("external_ref").unwrap_or(&Value::Null),
            parsed.get("person_id").unwrap_or(&Value::Null),
            &p.actor,
        )
        .await
    {
        Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}

async fn poll_events(
    State(state): State<ApiState>,
    headers: HeaderMap,
    Query(query): Query<HashMap<String, String>>,
) -> Response {
    let p = match principal(&state, &headers).await {
        Ok(p) => p,
        Err(e) => return map_error(e, state.tls_enabled),
    };
    if let Err(e) = require_service(&p, "events.read") {
        return map_error(e, state.tls_enabled);
    }
    match state
        .pc
        .poll_events(
            query.get("after").map(String::as_str),
            query.get("limit").map(String::as_str).unwrap_or("100"),
            &p.actor,
        )
        .await
    {
        Ok(v) => json_response(StatusCode::OK, v, state.tls_enabled, None),
        Err(e) => map_error(e, state.tls_enabled),
    }
}
