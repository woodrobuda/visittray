// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Phase 2 patient-channel operations matching the Python service.

use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use sqlx::Row;

use crate::error::{AppError, Result};
use crate::parse::{parse_int, parse_text};
use crate::service::Visittray;
use crate::store::{row_to_json, READ_NOTICE, SYNTHETIC_NOTICE};
use crate::timeutil::utc_now;

impl Visittray {
    async fn outbox(
        &self,
        event_type: &str,
        entity_type: &str,
        entity_id: &str,
        patient_id: Option<i64>,
        payload: Value,
    ) -> Result<()> {
        sqlx::query(
            "INSERT INTO event_outbox(event_type,entity_type,entity_id,patient_id,payload,created_at) VALUES(?,?,?,?,?,?)",
        )
        .bind(event_type)
        .bind(entity_type)
        .bind(entity_id)
        .bind(patient_id)
        .bind(payload.to_string())
        .bind(utc_now())
        .execute(&self.store.pool)
        .await?;
        Ok(())
    }

    async fn notify(&self, patient_id: i64, kind: &str, ref_id: &str) -> Result<()> {
        sqlx::query("INSERT OR IGNORE INTO notifications(patient_id,kind,ref,created_at) VALUES(?,?,?,?)")
            .bind(patient_id)
            .bind(kind)
            .bind(ref_id)
            .bind(utc_now())
            .execute(&self.store.pool)
            .await?;
        Ok(())
    }

    pub async fn resolve_patient_ref(&self, external_ref: Option<&Value>, patient_id: Option<&Value>) -> Result<i64> {
        if let Some(pid) = patient_id {
            if !pid.is_null() {
                return parse_int(pid, "patient_id", Some(1), None);
            }
        }
        let ref_id = parse_text(external_ref, "patient_ref", 64, true)?;
        let row = sqlx::query("SELECT person_id FROM identity_map WHERE external_ref=?")
            .bind(ref_id)
            .fetch_optional(&self.store.pool)
            .await?;
        row.map(|r| r.get("person_id"))
            .ok_or_else(|| AppError::not_found("No person found for id"))
    }

    pub async fn put_identity(&self, external_ref: &Value, person_id: &Value, actor: &str) -> Result<Value> {
        let ref_id = parse_text(Some(external_ref), "external_ref", 64, true)?;
        let person_id = parse_int(person_id, "person_id", Some(1), None)?;
        self.require_role(person_id, "patient", "person_id").await?;
        sqlx::query(
            "INSERT INTO identity_map(external_ref,person_id) VALUES(?,?) ON CONFLICT(external_ref) DO UPDATE SET person_id=excluded.person_id",
        )
        .bind(&ref_id)
        .bind(person_id)
        .execute(&self.store.pool)
        .await?;
        self.store
            .audit(
                actor,
                "put_identity",
                "person",
                Some(person_id.to_string()),
                Some(json!({"external_ref": ref_id})),
            )
            .await?;
        Ok(json!({
            "external_ref": ref_id,
            "person_id": person_id,
            "note": "Static synthetic placeholder for a later identity service"
        }))
    }

    pub async fn release_document(&self, document_id: i64, actor: &str) -> Result<Value> {
        let row = sqlx::query("SELECT patient_id, document_type FROM documents WHERE document_id=?")
            .bind(document_id)
            .fetch_optional(&self.store.pool)
            .await?
            .ok_or_else(|| AppError::not_found(format!("No document found for id {document_id}")))?;
        let patient_id: i64 = row.get("patient_id");
        let doc_type: String = row.get("document_type");
        sqlx::query("UPDATE documents SET visibility='patient', released_at=?, released_by=? WHERE document_id=?")
            .bind(utc_now())
            .bind(actor)
            .bind(document_id)
            .execute(&self.store.pool)
            .await?;
        let kind = if doc_type == "diagnosis-notice" {
            "notice"
        } else {
            "result"
        };
        self.notify(patient_id, kind, &document_id.to_string()).await?;
        self.outbox(
            "document.released",
            "document",
            &document_id.to_string(),
            Some(patient_id),
            json!({"document_id": document_id, "patient_id": patient_id}),
        )
        .await?;
        self.store
            .audit(
                actor,
                "release_document",
                "document",
                Some(document_id.to_string()),
                None,
            )
            .await?;
        self.get_document(document_id, actor).await
    }

    pub async fn ingest_release(&self, data: &Value, actor: &str) -> Result<Value> {
        let patient_id = self
            .resolve_patient_ref(data.get("patient_ref"), data.get("patient_id"))
            .await?;
        let provider_id = parse_int(
            data.get("provider_id").unwrap_or(&Value::Null),
            "provider_id",
            Some(1),
            None,
        )?;
        let doc_type = parse_text(data.get("document_type"), "document_type", 64, true)?;
        if ![
            "visit-summary",
            "lab-summary",
            "diagnosis-notice",
            "education-plan",
            "clinic-message",
        ]
        .contains(&doc_type.as_str())
        {
            return Err(AppError::bad("unsupported document_type"));
        }
        let external_ref = parse_text(data.get("external_ref"), "external_ref", 80, true)?;
        let text = parse_text(data.get("text"), "text", 200_000, false)?;
        let mut summary = parse_text(data.get("summary"), "summary", 2000, false)?;
        if doc_type == "diagnosis-notice" && !summary.contains(SYNTHETIC_NOTICE) {
            summary = format!("{SYNTHETIC_NOTICE}. {summary}").trim().to_string();
        }
        if let Some(existing) =
            sqlx::query("SELECT document_id FROM documents WHERE source_system=? AND external_ref=?")
                .bind("staffmissive")
                .bind(&external_ref)
                .fetch_optional(&self.store.pool)
                .await?
        {
            return self.get_document(existing.get("document_id"), actor).await;
        }
        let created = self
            .create_document(
                &json!({
                    "patient_id": patient_id,
                    "provider_id": provider_id,
                    "document_type": doc_type,
                    "summary": summary,
                    "text": text
                }),
                actor,
            )
            .await?;
        let doc_id = created["document_id"].as_i64().unwrap_or(0);
        let digest = hex::encode(Sha256::digest(text.as_bytes()));
        sqlx::query("UPDATE documents SET source_system=?, external_ref=?, content_sha256=? WHERE document_id=?")
            .bind("staffmissive")
            .bind(&external_ref)
            .bind(digest)
            .bind(doc_id)
            .execute(&self.store.pool)
            .await?;
        if data.get("release").and_then(|v| v.as_bool()).unwrap_or(false) {
            return self.release_document(doc_id, actor).await;
        }
        self.get_document(doc_id, actor).await
    }

    pub async fn put_learning_item(&self, external_ref: &str, data: &Value, actor: &str) -> Result<Value> {
        let patient_id = self
            .resolve_patient_ref(data.get("patient_ref"), data.get("patient_id"))
            .await?;
        let body = parse_text(data.get("body"), "body", 200_000, true)?;
        let digest = hex::encode(Sha256::digest(body.as_bytes()));
        let given = parse_text(data.get("body_sha256"), "body_sha256", 64, true)?;
        if given != digest {
            return Err(AppError::bad("body_sha256 does not match body"));
        }
        if let Some(existing) =
            sqlx::query("SELECT item_id, patient_id, external_ref, slug, revision, title, due_at, status, delivered_at FROM learning_items WHERE patient_id=? AND external_ref=?")
                .bind(patient_id)
                .bind(external_ref)
                .fetch_optional(&self.store.pool)
                .await?
        {
            return Ok(row_to_json(&existing));
        }
        let title = parse_text(data.get("title"), "title", 200, true)?;
        let slug = parse_text(data.get("slug"), "slug", 80, true)?;
        let revision = parse_int(data.get("revision").unwrap_or(&Value::Null), "revision", Some(1), None)?;
        let due = parse_text(data.get("due_at"), "due_at", 40, false)?;
        let result = sqlx::query(
            "INSERT INTO learning_items(patient_id,external_ref,slug,revision,title,body,body_sha256,due_at,status,delivered_at) VALUES(?,?,?,?,?,?,?,?, 'assigned', ?)",
        )
        .bind(patient_id)
        .bind(external_ref)
        .bind(slug)
        .bind(revision)
        .bind(title)
        .bind(&body)
        .bind(&digest)
        .bind(if due.is_empty() { None } else { Some(due) })
        .bind(utc_now())
        .execute(&self.store.pool)
        .await?;
        let item_id = result.last_insert_rowid();
        self.notify(patient_id, "learning", external_ref).await?;
        self.outbox(
            "learning.delivered",
            "learning",
            &item_id.to_string(),
            Some(patient_id),
            json!({"item_id": item_id, "patient_id": patient_id, "external_ref": external_ref}),
        )
        .await?;
        self.store
            .audit(actor, "put_learning", "learning", Some(item_id.to_string()), None)
            .await?;
        let row = sqlx::query(
            "SELECT item_id, patient_id, external_ref, slug, revision, title, due_at, status, delivered_at FROM learning_items WHERE item_id=?",
        )
        .bind(item_id)
        .fetch_one(&self.store.pool)
        .await?;
        let mut item = row_to_json(&row);
        item["notice"] = json!(SYNTHETIC_NOTICE);
        Ok(item)
    }

    pub async fn list_learning(&self, patient_id: Option<i64>, actor: &str) -> Result<Vec<Value>> {
        let rows = sqlx::query(
            "SELECT item_id, patient_id, external_ref, slug, revision, title, due_at, status, delivered_at FROM learning_items WHERE (? IS NULL OR patient_id=?) AND status='assigned' ORDER BY delivered_at DESC",
        )
        .bind(patient_id)
        .bind(patient_id)
        .fetch_all(&self.store.pool)
        .await?;
        self.store
            .audit(
                actor,
                "list_learning",
                "learning",
                None,
                Some(json!({"results": rows.len()})),
            )
            .await?;
        Ok(rows
            .iter()
            .map(|r| {
                let mut item = row_to_json(r);
                item["notice"] = json!(SYNTHETIC_NOTICE);
                item
            })
            .collect())
    }

    pub async fn get_learning(&self, item_id: i64, actor: &str, patient_id: Option<i64>) -> Result<Value> {
        let row = sqlx::query("SELECT * FROM learning_items WHERE item_id=?")
            .bind(item_id)
            .fetch_optional(&self.store.pool)
            .await?;
        let Some(row) = row else {
            return Err(AppError::not_found(format!("No learning item found for id {item_id}")));
        };
        let status: String = row.get("status");
        let owner: i64 = row.get("patient_id");
        if status != "assigned" || patient_id.is_some_and(|p| p != owner) {
            return Err(AppError::not_found(format!("No learning item found for id {item_id}")));
        }
        self.store
            .audit(actor, "read_learning", "learning", Some(item_id.to_string()), None)
            .await?;
        let mut item = row_to_json(&row);
        item["notice"] = json!(SYNTHETIC_NOTICE);
        item["read_notice"] = json!(READ_NOTICE);
        Ok(item)
    }

    pub async fn record_learning_read(
        &self,
        item_id: i64,
        patient_id: i64,
        data: &Value,
        actor: &str,
    ) -> Result<Value> {
        let event_id = parse_text(data.get("event_id"), "event_id", 80, true)?;
        self.get_learning(item_id, actor, Some(patient_id)).await?;
        let now = utc_now();
        let existing = sqlx::query("SELECT event_id FROM read_event_ids WHERE event_id=?")
            .bind(&event_id)
            .fetch_optional(&self.store.pool)
            .await?;
        if existing.is_some() {
            return Ok(
                json!({"recorded": true, "duplicate": true, "notice": READ_NOTICE, "synthetic_notice": SYNTHETIC_NOTICE}),
            );
        }
        sqlx::query("INSERT INTO read_event_ids(event_id, received_at) VALUES(?,?)")
            .bind(&event_id)
            .bind(&now)
            .execute(&self.store.pool)
            .await?;
        let current = sqlx::query("SELECT * FROM learning_reads WHERE item_id=? AND patient_id=?")
            .bind(item_id)
            .bind(patient_id)
            .fetch_optional(&self.store.pool)
            .await?;
        let first = current.is_none();
        if first {
            sqlx::query(
                "INSERT INTO learning_reads(item_id,patient_id,first_read_at,last_read_at,read_count,max_scroll_pct,dwell_seconds) VALUES(?,?,?,?,1,0,0)",
            )
            .bind(item_id)
            .bind(patient_id)
            .bind(&now)
            .bind(&now)
            .execute(&self.store.pool)
            .await?;
            self.outbox(
                "learning.first_open",
                "learning",
                &item_id.to_string(),
                Some(patient_id),
                json!({"item_id": item_id, "patient_id": patient_id}),
            )
            .await?;
        } else {
            sqlx::query(
                "UPDATE learning_reads SET last_read_at=?, read_count=read_count+1 WHERE item_id=? AND patient_id=?",
            )
            .bind(&now)
            .bind(item_id)
            .bind(patient_id)
            .execute(&self.store.pool)
            .await?;
        }
        self.store
            .audit(
                actor,
                "learning_read_event",
                "learning",
                Some(item_id.to_string()),
                None,
            )
            .await?;
        Ok(
            json!({"recorded": true, "duplicate": false, "read_count": 1, "notice": READ_NOTICE, "synthetic_notice": SYNTHETIC_NOTICE}),
        )
    }

    pub async fn list_notifications(&self, patient_id: i64, actor: &str) -> Result<Vec<Value>> {
        let rows = sqlx::query(
            "SELECT notification_id, patient_id, kind, created_at, read_at FROM notifications WHERE patient_id=? ORDER BY notification_id DESC",
        )
        .bind(patient_id)
        .fetch_all(&self.store.pool)
        .await?;
        self.store
            .audit(
                actor,
                "list_notifications",
                "notification",
                None,
                Some(json!({"results": rows.len()})),
            )
            .await?;
        Ok(rows
            .iter()
            .map(|r| {
                let mut item = row_to_json(r);
                let kind = item.get("kind").and_then(|v| v.as_str()).unwrap_or("");
                item["text"] = json!(match kind {
                    "result" => "A new result is available",
                    "learning" => "A new learning item is available",
                    "notice" => "A new notice is available",
                    _ => "A new item is available",
                });
                item["notice"] = json!(SYNTHETIC_NOTICE);
                item
            })
            .collect())
    }

    pub async fn ack_notification(&self, notification_id: i64, patient_id: i64, actor: &str) -> Result<Value> {
        let result = sqlx::query(
            "UPDATE notifications SET read_at=? WHERE notification_id=? AND patient_id=? AND read_at IS NULL",
        )
        .bind(utc_now())
        .bind(notification_id)
        .bind(patient_id)
        .execute(&self.store.pool)
        .await?;
        if result.rows_affected() == 0 {
            return Err(AppError::not_found(format!(
                "No notification found for id {notification_id}"
            )));
        }
        self.store
            .audit(
                actor,
                "ack_notification",
                "notification",
                Some(notification_id.to_string()),
                None,
            )
            .await?;
        let row =
            sqlx::query("SELECT notification_id, kind, created_at, read_at FROM notifications WHERE notification_id=?")
                .bind(notification_id)
                .fetch_one(&self.store.pool)
                .await?;
        Ok(row_to_json(&row))
    }

    pub async fn put_care_team(&self, data: &Value, actor: &str) -> Result<Value> {
        let provider_id = parse_int(
            data.get("provider_id").unwrap_or(&Value::Null),
            "provider_id",
            Some(1),
            None,
        )?;
        let patient_id = self
            .resolve_patient_ref(data.get("patient_ref"), data.get("patient_id"))
            .await?;
        self.require_role(provider_id, "provider", "provider_id").await?;
        let active = if matches!(data.get("active"), Some(Value::Bool(false))) {
            0
        } else {
            1
        };
        sqlx::query(
            "INSERT INTO care_team(provider_id,patient_id,active,updated_at) VALUES(?,?,?,?) ON CONFLICT(provider_id, patient_id) DO UPDATE SET active=excluded.active, updated_at=excluded.updated_at",
        )
        .bind(provider_id)
        .bind(patient_id)
        .bind(active)
        .bind(utc_now())
        .execute(&self.store.pool)
        .await?;
        self.store
            .audit(
                actor,
                "put_care_team",
                "person",
                Some(patient_id.to_string()),
                Some(json!({"provider_id": provider_id})),
            )
            .await?;
        Ok(json!({"provider_id": provider_id, "patient_id": patient_id, "active": active == 1}))
    }

    pub async fn poll_events(&self, after: Option<&str>, limit: &str, actor: &str) -> Result<Value> {
        let after_id = after.unwrap_or("0").parse::<i64>().unwrap_or(0);
        let limit_n = parse_int(&json!(limit), "limit", Some(1), Some(500))?;
        let rows = sqlx::query(
            "SELECT event_id, event_type, entity_type, entity_id, patient_id, payload, created_at FROM event_outbox WHERE event_id>? ORDER BY event_id LIMIT ?",
        )
        .bind(after_id)
        .bind(limit_n)
        .fetch_all(&self.store.pool)
        .await?;
        self.store
            .audit(
                actor,
                "poll_events",
                "event",
                None,
                Some(json!({"results": rows.len()})),
            )
            .await?;
        let events: Vec<Value> = rows
            .iter()
            .map(|r| {
                let mut item = row_to_json(r);
                if let Some(payload) = item.get("payload").and_then(|v| v.as_str()) {
                    item["payload"] = serde_json::from_str(payload).unwrap_or(json!({}));
                }
                item
            })
            .collect();
        let next = events
            .last()
            .and_then(|e| e.get("event_id"))
            .cloned()
            .unwrap_or(json!(after_id));
        Ok(json!({"events": events, "next_after": next}))
    }
}
