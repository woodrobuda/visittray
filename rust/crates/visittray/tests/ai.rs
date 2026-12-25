// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
#![cfg(feature = "ai")]

use std::collections::HashMap;

use serde_json::json;
use tempfile::tempdir;
use visittray::ai::ai_enabled;
use visittray::Visittray;

#[test]
fn kill_switch_default_off() {
    let env = HashMap::new();
    assert!(!visittray::ai::killswitch_for_test(&env));
}

#[tokio::test]
async fn tools_are_read_only_and_advisory() {
    std::env::set_var("REPO_AI_ENABLED", "1");
    std::env::remove_var("REPO_AI_DISABLED");
    let dir = tempdir().unwrap();
    let path = dir.path().join("pc.sqlite3");
    let pc = Visittray::open(&path).await.unwrap();
    let patient = pc
        .create_person(&json!({"first_name": "Quinn", "last_name": "Sample"}), "c")
        .await
        .unwrap();
    let provider = pc
        .create_person(
            &json!({"role": "provider", "first_name": "Ivo", "last_name": "Marsh"}),
            "c",
        )
        .await
        .unwrap();
    pc.create_appointment(
        &json!({"appointment_id": "APT-9", "patient_id": patient["person_id"], "provider_id": provider["person_id"], "starts_at": "2026-12-01T09:00:00Z"}),
        "c",
    )
    .await
    .unwrap();
    pc.add_review(&json!({"failure_reason": "MRN not found", "summary": "unlinked"}), "c")
        .await
        .unwrap();
    let runtime = visittray::ai::open_runtime(path.to_str().unwrap()).await.unwrap();
    let directory = runtime.call_tool("directory_entries", &json!({})).await.unwrap();
    assert!(directory.to_string().contains("QS") || directory.to_string().contains("IM"));
    assert!(!directory.to_string().contains("Quinn"));
    let summary = runtime.call_tool("review_queue_summary", &json!({})).await.unwrap();
    assert_eq!(summary["open_items"], 1);
    let visit = runtime
        .call_tool("visit_status", &json!({"appointment_id": "APT-9"}))
        .await
        .unwrap();
    assert_eq!(visit["appointment_id"], "APT-9");
    let checklist = runtime
        .call_tool("missing_document_checklist", &json!({}))
        .await
        .unwrap();
    assert_eq!(checklist["open_review_items"], 1);
    let note = runtime.call_tool("draft_staff_note", &json!({})).await.unwrap();
    assert_eq!(note["sent"], false);
    assert_eq!(note["never_sent_to_patients"], true);
    let proposal = runtime.call_tool("propose_change", &json!({})).await.unwrap();
    assert_eq!(proposal["status"], "proposed_not_applied");
    let before = std::fs::read(&path).unwrap();
    let _ = runtime.call_tool("review_queue", &json!({})).await.unwrap();
    let after = std::fs::read(&path).unwrap();
    assert_eq!(before, after);
}

#[test]
fn disabled_override_wins() {
    let mut env = HashMap::new();
    env.insert("REPO_AI_ENABLED".into(), "1".into());
    env.insert("REPO_AI_DISABLED".into(), "1".into());
    assert!(!visittray::ai::killswitch_for_test(&env));
    let _ = ai_enabled;
}
