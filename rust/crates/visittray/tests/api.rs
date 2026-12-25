// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
use std::sync::Arc;

use serde_json::{json, Value};
use tempfile::tempdir;
use visittray::api::{router, ApiState};
use visittray::Visittray;

struct Client {
    base: String,
    http: reqwest::Client,
    tokens: std::collections::HashMap<String, String>,
}

impl Client {
    async fn call(&self, method: &str, path: &str, body: Option<Value>, token: Option<&str>) -> (u16, Value) {
        self.call_raw(method, path, body.map(|b| serde_json::to_vec(&b).unwrap()), token)
            .await
    }

    async fn call_raw(&self, method: &str, path: &str, body: Option<Vec<u8>>, token: Option<&str>) -> (u16, Value) {
        let mut req = self
            .http
            .request(method.parse().unwrap(), format!("{}{path}", self.base));
        if let Some(token) = token {
            req = req.header("Authorization", format!("Bearer {token}"));
        }
        if let Some(body) = body {
            req = req.header("Content-Type", "application/json").body(body);
        }
        let response = req.send().await.unwrap();
        let status = response.status().as_u16();
        let bytes = response.bytes().await.unwrap();
        let value = if bytes.is_empty() {
            Value::Null
        } else {
            serde_json::from_slice(&bytes).unwrap_or(Value::Null)
        };
        (status, value)
    }
}

async fn spawn() -> (tempfile::TempDir, Client, Visittray) {
    let dir = tempdir().unwrap();
    let pc = Visittray::open(dir.path().join("pc.sqlite3")).await.unwrap();
    let mut tokens = std::collections::HashMap::new();
    for role in ["read", "write", "admin"] {
        tokens.insert(
            role.to_string(),
            pc.store.create_token(&format!("{role}-user"), role).await.unwrap(),
        );
    }
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    let state = ApiState {
        pc: Arc::new(pc.clone()),
        tls_enabled: false,
    };
    tokio::spawn(async move {
        axum::serve(listener, router(state)).await.unwrap();
    });
    let client = Client {
        base: format!("http://{addr}"),
        http: reqwest::Client::new(),
        tokens,
    };
    (dir, client, pc)
}

#[tokio::test]
async fn auth_roles_actor() {
    let (_dir, api, pc) = spawn().await;
    assert_eq!(api.call("GET", "/health", None, None).await.0, 200);
    assert_eq!(api.call("GET", "/people", None, None).await.0, 401);
    assert_eq!(
        api.call(
            "POST",
            "/people",
            Some(json!({"first_name": "A", "last_name": "B"})),
            Some(&api.tokens["read"])
        )
        .await
        .0,
        403
    );
    let (status, person) = api
        .call(
            "POST",
            "/people",
            Some(json!({"first_name": "A", "last_name": "B"})),
            Some(&api.tokens["write"]),
        )
        .await;
    assert_eq!(status, 201);
    let events = pc
        .store
        .audit_events(Some("person"), Some(&person["person_id"].to_string()), &json!(100))
        .await
        .unwrap();
    assert!(events.iter().all(|e| e["actor"] == "write-user"));
    assert_eq!(
        api.call(
            "GET",
            &format!("/people/{}", person["person_id"]),
            None,
            Some(&api.tokens["read"])
        )
        .await
        .0,
        200
    );
    assert_eq!(api.call("GET", "/audit", None, Some(&api.tokens["write"])).await.0, 403);
}

#[tokio::test]
async fn full_flow() {
    let (_dir, api, _) = spawn().await;
    let w = &api.tokens["write"];
    let pt = api
        .call(
            "POST",
            "/people",
            Some(json!({"first_name": "Avery", "last_name": "Example"})),
            Some(w),
        )
        .await
        .1["person_id"]
        .clone();
    let pr = api
        .call(
            "POST",
            "/people",
            Some(json!({"role": "provider", "first_name": "B", "last_name": "S"})),
            Some(w),
        )
        .await
        .1["person_id"]
        .clone();
    let spec = api
        .call("POST", "/specializations", Some(json!({"short_name": "CARD"})), Some(w))
        .await
        .1;
    assert_eq!(
        api.call(
            "POST",
            &format!("/providers/{pr}/specializations"),
            Some(json!({"specialization_id": spec["specialization_id"]})),
            Some(w),
        )
        .await
        .0,
        200
    );
    assert_eq!(
        api.call(
            "POST",
            "/appointments",
            Some(json!({"appointment_id": "X1", "patient_id": pt, "provider_id": pr, "starts_at": "2026-12-01T09:00:00Z"})),
            Some(w),
        )
        .await
        .0,
        201
    );
    let doc = api
        .call(
            "POST",
            "/documents",
            Some(json!({"patient_id": pt, "provider_id": pr, "document_type": "summary", "requested_by": pr})),
            Some(w),
        )
        .await
        .1;
    assert_eq!(
        api.call(
            "POST",
            &format!("/documents/{}/request-decision", doc["document_id"]),
            Some(json!({"decision": "approved", "decided_by": pr})),
            Some(w),
        )
        .await
        .0,
        200
    );
    assert_eq!(
        api.call("GET", &format!("/documents?patient_id={pt}"), None, Some(w))
            .await
            .1
            .as_array()
            .unwrap()
            .len(),
        1
    );
    let review = api
        .call("POST", "/reviews", Some(json!({"summary": "unlinked"})), Some(w))
        .await
        .1;
    assert_eq!(
        api.call(
            "POST",
            &format!("/reviews/{}/resolve", review["review_id"]),
            Some(json!({})),
            Some(w)
        )
        .await
        .0,
        200
    );
    assert_eq!(api.call("GET", "/reviews?status=resolved", None, Some(w)).await.0, 200);
}

#[tokio::test]
async fn errors() {
    let (_dir, api, _) = spawn().await;
    let w = &api.tokens["write"];
    assert_eq!(api.call("GET", "/people/999", None, Some(w)).await.0, 404);
    assert_eq!(api.call("GET", "/people?limit=x", None, Some(w)).await.0, 400);
    assert_eq!(
        api.call("GET", "/appointments?patient_id=abc", None, Some(w)).await.0,
        400
    );
    assert_eq!(
        api.call_raw("POST", "/people", Some(b"{".to_vec()), Some(w)).await.0,
        400
    );
    assert_eq!(
        api.call("POST", "/appointments", Some(json!({"appointment_id": "Z"})), Some(w))
            .await
            .0,
        400
    );
}

#[tokio::test]
async fn method_not_allowed_and_unknown_route() {
    let (_dir, api, _) = spawn().await;
    assert_eq!(
        api.call("PUT", "/people", None, Some(&api.tokens["write"])).await.0,
        405
    );
    assert_eq!(
        api.call("GET", "/no-such", None, Some(&api.tokens["write"])).await.0,
        404
    );
}
