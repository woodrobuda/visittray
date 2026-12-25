// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
use std::sync::Arc;

use serde_json::json;
use tempfile::tempdir;
use visittray::ui::{new_state, router};
use visittray::Visittray;

struct UiClient {
    base: String,
    http: reqwest::Client,
    cookie: Option<String>,
}

impl UiClient {
    async fn get(&self, path: &str) -> (u16, String) {
        let mut req = self.http.get(format!("{}{path}", self.base));
        if let Some(cookie) = &self.cookie {
            req = req.header("Cookie", format!("ui_session={cookie}"));
        }
        let response = req.send().await.unwrap();
        (response.status().as_u16(), response.text().await.unwrap())
    }

    async fn login(&mut self, token: &str) {
        let response = self
            .http
            .post(format!("{}/login", self.base))
            .header("Content-Type", "application/x-www-form-urlencoded")
            .body(format!("token={token}"))
            .send()
            .await
            .unwrap();
        assert_eq!(response.status().as_u16(), 303);
        let cookie = response
            .headers()
            .get("set-cookie")
            .unwrap()
            .to_str()
            .unwrap()
            .split(';')
            .next()
            .unwrap()
            .strip_prefix("ui_session=")
            .unwrap()
            .to_string();
        self.cookie = Some(cookie);
    }
}

async fn spawn() -> (
    tempfile::TempDir,
    UiClient,
    std::collections::HashMap<String, String>,
    i64,
) {
    let dir = tempdir().unwrap();
    let pc = Visittray::open(dir.path().join("pc.sqlite3")).await.unwrap();
    let mut tokens = std::collections::HashMap::new();
    for role in ["read", "write", "admin"] {
        tokens.insert(
            role.to_string(),
            pc.store.create_token(&format!("{role}-staff"), role).await.unwrap(),
        );
    }
    let patient = pc
        .create_person(
            &json!({"role": "patient", "first_name": "Rhea", "last_name": "Solano", "medical_record_number": "SYN-100"}),
            "seed",
        )
        .await
        .unwrap();
    let provider = pc
        .create_person(
            &json!({"role": "provider", "first_name": "Ivo", "last_name": "Marsh"}),
            "seed",
        )
        .await
        .unwrap();
    pc.create_appointment(
        &json!({"appointment_id": "APT-1", "patient_id": patient["person_id"], "provider_id": provider["person_id"], "starts_at": "2026-11-20T09:30:00"}),
        "seed",
    )
    .await
    .unwrap();
    let doc = pc
        .create_document(
            &json!({"patient_id": patient["person_id"], "provider_id": provider["person_id"], "document_type": "Referral", "summary": "<script>alert(1)</script>", "text": "Synthetic referral letter.", "requested_by": provider["person_id"]}),
            "seed",
        )
        .await
        .unwrap();
    pc.add_review(&json!({"failure_reason": "MRN not found", "patient_name": "R Solano", "document_type": "Lab", "text": "Synthetic lab result"}), "seed")
        .await
        .unwrap();
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    let state = new_state(
        Arc::new(pc),
        false,
        vec!["127.0.0.1".into(), "localhost".into(), "::1".into()],
    );
    tokio::spawn(async move {
        axum::serve(listener, router(state)).await.unwrap();
    });
    (
        dir,
        UiClient {
            base: format!("http://{addr}"),
            http: reqwest::Client::builder()
                .redirect(reqwest::redirect::Policy::none())
                .build()
                .unwrap(),
            cookie: None,
        },
        tokens,
        doc["document_id"].as_i64().unwrap(),
    )
}

#[tokio::test]
async fn unauthenticated_redirects_to_login() {
    let (_dir, client, _, _) = spawn().await;
    let (status, _) = client.get("/").await;
    assert_eq!(status, 303);
    let (status, text) = client.get("/login").await;
    assert_eq!(status, 200);
    assert!(text.contains("name=\"token\""));
}

#[tokio::test]
async fn overview_and_escape() {
    let (_dir, mut client, tokens, doc) = spawn().await;
    client.login(&tokens["read"]).await;
    let (status, text) = client.get("/").await;
    assert_eq!(status, 200);
    assert!(text.contains("Open review items"));
    let (status, text) = client.get(&format!("/documents/{doc}")).await;
    assert_eq!(status, 200);
    assert!(text.contains("Synthetic referral letter."));
    assert!(!text.contains("<script>alert(1)</script>"));
    assert!(text.contains("&lt;script&gt;"));
    assert!(!text.contains("/decision"));
}

#[tokio::test]
async fn directory_search() {
    let (_dir, mut client, tokens, _) = spawn().await;
    client.login(&tokens["read"]).await;
    let (_, text) = client.get("/people?role=patient&last_name=Sol").await;
    assert!(text.contains("Rhea Solano"));
    assert!(!text.contains("Ivo Marsh"));
}

#[tokio::test]
async fn read_role_cannot_open_write_pages() {
    let (_dir, mut client, tokens, _) = spawn().await;
    client.login(&tokens["read"]).await;
    assert_eq!(client.get("/people/new").await.0, 403);
    assert_eq!(client.get("/audit").await.0, 403);
}

#[tokio::test]
async fn css_is_public() {
    let (_dir, client, _, _) = spawn().await;
    let (status, text) = client.get("/static/ui.css").await;
    assert_eq!(status, 200);
    assert!(text.contains("prefers-color-scheme:dark"));
    assert!(!text.contains("http://"));
}
