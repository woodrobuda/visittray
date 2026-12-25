// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
use serde_json::json;
use tempfile::tempdir;
use visittray::parse::{parse_bool, parse_int, parse_text, scrub};
use visittray::store::{require_bind_policy, Store};

#[test]
fn parse_bool_strict() {
    for (value, expected) in [
        (json!(true), true),
        (json!(false), false),
        (json!("true"), true),
        (json!("false"), false),
        (json!("0"), false),
        (json!("1"), true),
        (json!(0), false),
        (json!(1), true),
        (json!("No"), false),
    ] {
        assert_eq!(parse_bool(&value, "value").unwrap(), expected);
    }
}

#[test]
fn parse_bool_rejects() {
    for value in [
        json!(""),
        json!("maybe"),
        json!(2),
        json!(null),
        json!([]),
        json!("falsey"),
    ] {
        assert!(parse_bool(&value, "value").is_err());
    }
}

#[test]
fn parse_int_bounds() {
    assert_eq!(parse_int(&json!("5"), "x", Some(1), Some(10)).unwrap(), 5);
    for bad in [
        json!("0"),
        json!("11"),
        json!("abc"),
        json!(true),
        json!(null),
        json!(1.5),
    ] {
        assert!(parse_int(&bad, "x", Some(1), Some(10)).is_err());
    }
}

#[test]
fn parse_text_controls_and_length() {
    assert_eq!(parse_text(Some(&json!("  ok ")), "f", 2000, false).unwrap(), "ok");
    assert!(parse_text(Some(&json!("a\u{0000}b")), "f", 2000, false).is_err());
    assert!(parse_text(Some(&json!("xxxxxxxxxxX")), "f", 10, false).is_err());
    assert!(parse_text(Some(&json!("")), "f", 10, true).is_err());
}

#[test]
fn scrub_removes_sensitive_keys_recursively() {
    let cleaned = scrub(&json!({"ssn": "x", "a": 1, "nested": {"password": "p", "b": 2}}));
    assert_eq!(cleaned, json!({"a": 1, "nested": {"b": 2}}));
}

#[tokio::test]
async fn tokens_hashed_and_revocable() {
    let dir = tempdir().unwrap();
    let store = Store::open(dir.path().join("t.sqlite3")).await.unwrap();
    let token = store.create_token("alice", "write").await.unwrap();
    let stored: (String,) = sqlx::query_as("SELECT token_sha256 FROM api_tokens")
        .fetch_one(&store.pool)
        .await
        .unwrap();
    assert_ne!(stored.0, token);
    let principal = store.authenticate(&token).await.unwrap().unwrap();
    assert_eq!(principal.actor, "alice");
    assert!(principal.has("read"));
    assert!(!principal.has("admin"));
    store.revoke_token(principal.token_id).await.unwrap();
    assert!(store.authenticate(&token).await.unwrap().is_none());
    assert!(store.create_token("bad actor!", "read").await.is_err());
}

#[test]
fn non_loopback_requires_tls() {
    assert!(require_bind_policy("0.0.0.0", None, None, false).is_err());
    assert!(require_bind_policy("127.0.0.1", Some("only-cert.pem"), None, false).is_err());
    assert!(require_bind_policy("0.0.0.0", None, None, true).is_ok());
}
