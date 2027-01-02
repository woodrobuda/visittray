// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Deterministic dump of the Rust service for cross-language parity checks.

use std::env;
use std::path::PathBuf;

use serde_json::{json, Value};
use visittray::Visittray;

const FIXED_NOW: &str = "2026-12-01T12:00:00+00:00";

#[tokio::main]
async fn main() {
    env::set_var("VISITTRAY_NOW", FIXED_NOW);
    let out = env::args().nth(1).map(PathBuf::from);
    let dir = tempfile_dir();
    let db = dir.join("parity.sqlite3");
    let dump = run(&db).await.expect("parity dump");
    let encoded = serde_json::to_string_pretty(&dump).unwrap();
    if let Some(path) = out {
        std::fs::write(path, encoded).unwrap();
    } else {
        println!("{encoded}");
    }
}

fn tempfile_dir() -> PathBuf {
    let dir = env::temp_dir().join(format!("pc-parity-{}", std::process::id()));
    let _ = std::fs::create_dir_all(&dir);
    dir
}

async fn run(db: &std::path::Path) -> Result<Value, visittray::AppError> {
    let pc = Visittray::open(db).await?;
    let patient = pc
        .create_person(
            &json!({"role": "patient", "first_name": "Sample", "last_name": "Patient", "medical_record_number": "MRN-001"}),
            "parity",
        )
        .await?;
    let provider = pc
        .create_person(
            &json!({"role": "provider", "first_name": "Sample", "last_name": "Provider"}),
            "parity",
        )
        .await?;
    let spec = pc
        .add_specialization(&json!("CARD"), &json!("Cardiology"), "parity")
        .await?;
    pc.assign_specialization(
        provider["person_id"].as_i64().unwrap(),
        spec["specialization_id"].as_i64().unwrap(),
        "parity",
    )
    .await?;
    let appt = pc
        .create_appointment(
            &json!({
                "appointment_id": "APT-1",
                "patient_id": patient["person_id"],
                "provider_id": provider["person_id"],
                "starts_at": "2026-12-01T09:00:00Z",
                "remarks": "synthetic"
            }),
            "parity",
        )
        .await?;
    let long_text = "synthetic ".repeat(40);
    let doc = pc
        .create_document(
            &json!({
                "patient_id": patient["person_id"],
                "provider_id": provider["person_id"],
                "document_type": "visit-summary",
                "summary": "Follow-up visit",
                "text": long_text,
                "requested_by": provider["person_id"]
            }),
            "parity",
        )
        .await?;
    let decided = pc
        .decide_request(
            doc["document_id"].as_i64().unwrap(),
            &json!("approved"),
            provider["person_id"].as_i64().unwrap(),
            "parity",
        )
        .await?;
    let review = pc
        .add_review(
            &json!({"patient_name": "Synthetic Person", "summary": "unlinked", "failure_reason": "MRN not found", "text": "x".repeat(300)}),
            "parity",
        )
        .await?;
    let resolved = pc
        .resolve_review(review["review_id"].as_i64().unwrap(), "parity")
        .await?;
    pc.store.create_token("parity-staff", "read").await?;
    let enrollment = pc
        .create_enrollment(patient["person_id"].as_i64().unwrap(), "parity", None)
        .await?;
    let session = pc
        .enroll(enrollment.get("code").unwrap_or(&json!("")), &json!("parity-phone"))
        .await?;
    pc.record_read_event(
        doc["document_id"].as_i64().unwrap(),
        patient["person_id"].as_i64().unwrap(),
        &json!({"event_id": "parity-evt-1", "session_id": "parity", "scroll_pct": 50, "dwell_seconds": 8, "client": "parity"}),
        &format!("patient-{}", patient["person_id"].as_i64().unwrap()),
    )
    .await?;
    let engagement = pc.engagement(patient["person_id"].as_i64().unwrap(), "parity").await?;
    let tokens = pc.store.list_tokens().await?;
    let errors = json!({
        "missing_last_name": pc.create_person(&json!({"first_name": "A"}), "parity").await.err().map(|e| e.client_message()),
        "bad_role_filter": pc.search_people("parity", Some("admin"), "", "", "", &json!(50)).await.err().map(|e| e.client_message()),
        "unknown_person": pc.person(999, "parity").await.err().map(|e| e.client_message()),
        "already_decided": pc.decide_request(doc["document_id"].as_i64().unwrap(), &json!("rejected"), provider["person_id"].as_i64().unwrap(), "parity").await.err().map(|e| e.client_message()),
    });
    Ok(json!({
        "patient": strip(patient),
        "provider": strip(provider),
        "specialization": spec,
        "appointment": strip(appt),
        "document": strip(doc),
        "decision": strip(decided),
        "review": strip(review),
        "resolved": strip(resolved),
        "search_patients": pc.search_people("parity", Some("patient"), "", "", "", &json!(50)).await?.into_iter().map(strip).collect::<Vec<_>>(),
        "appointments": pc.list_appointments("parity", None, None, &json!(50)).await?.into_iter().map(strip).collect::<Vec<_>>(),
        "documents": pc.list_documents("parity", None, None, &json!(50)).await?.into_iter().map(strip).collect::<Vec<_>>(),
        "reviews_resolved": pc.list_reviews("parity", "resolved", &json!(50)).await?.into_iter().map(strip).collect::<Vec<_>>(),
        "errors": errors,
        "enrollment_person": enrollment["person_id"],
        "enroll_person": session["person_id"],
        "engagement": {
            "patient_id": engagement["patient_id"],
            "read_count": engagement["documents"].as_array().and_then(|d| d.first()).and_then(|d| d.get("read_count")).cloned().unwrap_or(json!(0)),
            "notice": engagement["notice"],
        },
        "tokens": tokens.iter().map(|row| json!({
            "actor": row.get("actor"),
            "role": row.get("role"),
            "principal_type": row.get("principal_type"),
            "legacy": row.get("legacy"),
        })).collect::<Vec<_>>(),
    }))
}

fn strip(mut value: Value) -> Value {
    strip_times(&mut value);
    value
}

fn strip_times(value: &mut Value) {
    match value {
        Value::Object(map) => {
            for (k, v) in map.iter_mut() {
                if matches!(k.as_str(), "created_at" | "updated_at" | "requested_at" | "decided_at") {
                    *v = json!("<ts>");
                } else {
                    strip_times(v);
                }
            }
        }
        Value::Array(items) => {
            for item in items {
                strip_times(item);
            }
        }
        _ => {}
    }
}
