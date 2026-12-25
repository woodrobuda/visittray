// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Local read-only web chat UI. Advisory only; never sends messages to patients.

use std::sync::Arc;

use axum::extract::State;
use axum::http::{header, HeaderValue, StatusCode};
use axum::response::{Html, IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use serde::Deserialize;
use serde_json::{json, Value};

use super::backend::{complete, BackendConfig};
use super::tools::Runtime;
use crate::error::AppError;
use crate::store::is_loopback;

#[derive(Clone)]
struct ChatState {
    runtime: Arc<Runtime>,
}

pub async fn serve(runtime: Runtime, host: &str, port: u16) -> Result<(), AppError> {
    if !is_loopback(host) {
        return Err(AppError::bad(
            "AI web chat binds to loopback unless a reverse proxy is used",
        ));
    }
    let app = Router::new()
        .route("/", get(index))
        .route("/api/tools", get(list_tools))
        .route("/api/chat", post(chat))
        .with_state(ChatState {
            runtime: Arc::new(runtime),
        });
    let addr = format!("{host}:{port}");
    let listener = tokio::net::TcpListener::bind(&addr)
        .await
        .map_err(|e| AppError::Internal(e.to_string()))?;
    println!("Visittray AI chat on http://{host}:{port}");
    axum::serve(listener, app)
        .await
        .map_err(|e| AppError::Internal(e.to_string()))?;
    Ok(())
}

async fn index() -> Response {
    let mut response = Html(
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>Staff AI chat</title></head>\
         <body><h1>Staff AI chat (read-only)</h1>\
         <p>Advisory only. Synthetic data. AI never sends messages to patients. A human approves any change.</p>\
         <form method=\"post\" action=\"/api/chat\"><label>Question <input name=\"q\"></label>\
         <button type=\"submit\">Ask</button></form>\
         <p>Tools: directory entries, appointments, document status, review queue, visit status, missing-document checklist, draft staff note.</p>\
         </body></html>",
    )
    .into_response();
    response.headers_mut().insert(
        header::CONTENT_SECURITY_POLICY,
        HeaderValue::from_static("default-src 'none'; form-action 'self'; frame-ancestors 'none'"),
    );
    response
}

async fn list_tools(State(state): State<ChatState>) -> Json<Value> {
    Json(json!(state
        .runtime
        .tools()
        .iter()
        .map(|t| json!({"name": t.name, "description": t.description}))
        .collect::<Vec<_>>()))
}

#[derive(Deserialize)]
struct ChatForm {
    q: Option<String>,
    question: Option<String>,
}

async fn chat(State(state): State<ChatState>, body: axum::body::Bytes) -> Response {
    let form = parse_chat_body(&body);
    let question = form.q.or(form.question).unwrap_or_default();
    let tool_result = if question.to_ascii_lowercase().contains("review") {
        state.runtime.call("review_queue_summary", &json!({})).await
    } else if question.to_ascii_lowercase().contains("missing") || question.to_ascii_lowercase().contains("checklist") {
        state.runtime.call("missing_document_checklist", &json!({})).await
    } else if question.to_ascii_lowercase().contains("note") {
        state.runtime.call("draft_staff_note", &json!({})).await
    } else if question.to_ascii_lowercase().contains("visit") {
        state.runtime.call("appointments", &json!({})).await
    } else {
        state.runtime.call("directory_entries", &json!({})).await
    };
    let facts = match tool_result {
        Ok(v) => v,
        Err(e) => return (StatusCode::BAD_REQUEST, Json(json!({"error": e.client_message()}))).into_response(),
    };
    let answer = match BackendConfig::from_env() {
        Ok(cfg) => complete(
            &cfg,
            "You are a read-only staff assistant. Never send messages to patients. Never claim a change was applied.",
            &format!("Question: {question}\nFacts: {facts}"),
        )
        .await
        .unwrap_or_else(|_| format!("Advisory summary (no model): {facts}")),
        Err(_) => format!("Advisory summary (model backend off): {facts}"),
    };
    Json(json!({
        "answer": answer,
        "advisory": true,
        "read_only": true,
        "sent_to_patient": false
    }))
    .into_response()
}

fn parse_chat_body(bytes: &[u8]) -> ChatForm {
    if let Ok(form) = serde_json::from_slice::<ChatForm>(bytes) {
        return form;
    }
    let mut q = None;
    for (k, v) in form_urlencoded::parse(bytes) {
        if k == "q" || k == "question" {
            q = Some(v.into_owned());
        }
    }
    ChatForm { q, question: None }
}
