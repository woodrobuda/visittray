// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
use serde_json::json;
use tempfile::tempdir;
use visittray::Visittray;

async fn pc() -> (tempfile::TempDir, Visittray) {
    let dir = tempdir().unwrap();
    let pc = Visittray::open(dir.path().join("pc.sqlite3")).await.unwrap();
    (dir, pc)
}

async fn people(pc: &Visittray) -> (i64, i64) {
    let patient = pc
        .create_person(
            &json!({"first_name": "Avery", "last_name": "Example", "medical_record_number": "DEMO-1"}),
            "clerk",
        )
        .await
        .unwrap();
    let provider = pc
        .create_person(
            &json!({"role": "provider", "first_name": "Blake", "last_name": "Sample"}),
            "clerk",
        )
        .await
        .unwrap();
    (
        patient["person_id"].as_i64().unwrap(),
        provider["person_id"].as_i64().unwrap(),
    )
}

#[tokio::test]
async fn minimal_person_and_unique_mrn() {
    let (_dir, pc) = pc().await;
    pc.create_person(&json!({"first_name": "A", "last_name": "B"}), "c")
        .await
        .unwrap();
    pc.create_person(&json!({"first_name": "C", "last_name": "D"}), "c")
        .await
        .unwrap();
    pc.create_person(
        &json!({"first_name": "E", "last_name": "F", "medical_record_number": "M1"}),
        "c",
    )
    .await
    .unwrap();
    let err = pc
        .create_person(
            &json!({"first_name": "G", "last_name": "H", "medical_record_number": "M1"}),
            "c",
        )
        .await
        .unwrap_err();
    assert_eq!(err.status(), 409);
}

#[tokio::test]
async fn person_validation() {
    let (_dir, pc) = pc().await;
    for bad in [
        json!({"first_name": "A"}),
        json!({"first_name": "A", "last_name": "B", "role": "x"}),
        json!({"first_name": "A", "last_name": "B", "nickname": "n"}),
        json!({"first_name": "A", "last_name": "B", "birth_date": "1/2/1990"}),
    ] {
        assert_eq!(pc.create_person(&bad, "c").await.unwrap_err().status(), 400);
    }
}

#[tokio::test]
async fn search_and_roles() {
    let (_dir, pc) = pc().await;
    people(&pc).await;
    assert_eq!(
        pc.search_people("c", Some("provider"), "", "", "", &json!(50))
            .await
            .unwrap()
            .len(),
        1
    );
    assert_eq!(
        pc.search_people("c", None, "", "Exa", "", &json!(50))
            .await
            .unwrap()
            .len(),
        1
    );
    assert_eq!(
        pc.search_people("c", Some("admin"), "", "", "", &json!(50))
            .await
            .unwrap_err()
            .status(),
        400
    );
}

#[tokio::test]
async fn appointments_require_roles() {
    let (_dir, pc) = pc().await;
    let (pt, pr) = people(&pc).await;
    pc.create_appointment(
        &json!({"appointment_id": "A-1", "patient_id": pt, "provider_id": pr, "starts_at": "2026-12-01T09:00:00Z"}),
        "c",
    )
    .await
    .unwrap();
    assert_eq!(
        pc.list_appointments("c", Some(pt), None, &json!(500))
            .await
            .unwrap()
            .len(),
        1
    );
    assert_eq!(
        pc.create_appointment(
            &json!({"appointment_id": "A-2", "patient_id": pr, "provider_id": pt, "starts_at": "2026-12-01T09:00:00Z"}),
            "c",
        )
        .await
        .unwrap_err()
        .status(),
        400
    );
}

#[tokio::test]
async fn documents_chunked_and_requests() {
    let (_dir, pc) = pc().await;
    let (pt, pr) = people(&pc).await;
    let long_text = "synthetic ".repeat(2000);
    let doc = pc
        .create_document(
            &json!({"patient_id": pt, "provider_id": pr, "document_type": "note", "text": long_text, "requested_by": pr}),
            "c",
        )
        .await
        .unwrap();
    let got = pc
        .get_document(doc["document_id"].as_i64().unwrap(), "c")
        .await
        .unwrap();
    assert_eq!(got["text"].as_str().unwrap(), long_text.trim());
    assert_eq!(
        pc.decide_request(doc["document_id"].as_i64().unwrap(), &json!("approved"), pt, "c")
            .await
            .unwrap_err()
            .status(),
        400
    );
    let decided = pc
        .decide_request(doc["document_id"].as_i64().unwrap(), &json!("approved"), pr, "c")
        .await
        .unwrap();
    assert_eq!(decided["status"], "approved");
    assert_eq!(decided["decided_actor"], "c");
    assert_eq!(
        pc.decide_request(doc["document_id"].as_i64().unwrap(), &json!("rejected"), pr, "c")
            .await
            .unwrap_err()
            .status(),
        404
    );
    assert_eq!(
        pc.create_document(
            &json!({"patient_id": pt, "provider_id": pr, "document_type": "n", "requested_by": pt}),
            "c",
        )
        .await
        .unwrap_err()
        .status(),
        400
    );
    assert_eq!(
        pc.list_documents("c", Some(pt), None, &json!(100)).await.unwrap().len(),
        1
    );
}

#[tokio::test]
async fn reviews() {
    let (_dir, pc) = pc().await;
    let review = pc
        .add_review(
            &json!({"patient_name": "Synthetic Person", "summary": "unlinked", "text": "x".repeat(600)}),
            "c",
        )
        .await
        .unwrap();
    assert_eq!(pc.list_reviews("c", "open", &json!(100)).await.unwrap().len(), 1);
    pc.resolve_review(review["review_id"].as_i64().unwrap(), "c")
        .await
        .unwrap();
    assert!(pc.list_reviews("c", "open", &json!(100)).await.unwrap().is_empty());
    assert_eq!(pc.list_reviews("c", "resolved", &json!(100)).await.unwrap().len(), 1);
    assert_eq!(pc.resolve_review(999, "c").await.unwrap_err().status(), 404);
    assert_eq!(
        pc.add_review(&json!({"bogus": 1}), "c").await.unwrap_err().status(),
        400
    );
}

#[tokio::test]
async fn reads_audited() {
    let (_dir, pc) = pc().await;
    let (pt, _) = people(&pc).await;
    pc.person(pt, "viewer").await.unwrap();
    let events = pc
        .store
        .audit_events(Some("person"), Some(&pt.to_string()), &json!(100))
        .await
        .unwrap();
    assert!(events
        .iter()
        .any(|e| e["actor"] == "viewer" && e["action"] == "read_person"));
}

#[tokio::test]
async fn readme_examples() {
    let (_dir, pc) = pc().await;
    let person = pc
        .create_person(
            &json!({"role": "patient", "first_name": "Sample", "last_name": "Patient", "medical_record_number": "MRN-001"}),
            "clerk",
        )
        .await
        .unwrap();
    assert!(person["person_id"].as_i64().unwrap() > 0);
    assert_eq!(person["middle_name"], "");
    assert_eq!(person["street"], "");
    pc.create_person(
        &json!({"role": "provider", "first_name": "Sample", "last_name": "Provider"}),
        "clerk",
    )
    .await
    .unwrap();
    let doc = pc
        .create_document(
            &json!({"patient_id": 1, "provider_id": 2, "document_type": "visit-summary", "summary": "Follow-up visit", "text": "Synthetic example text"}),
            "clerk",
        )
        .await
        .unwrap();
    assert_eq!(doc["text"], "Synthetic example text");
}
