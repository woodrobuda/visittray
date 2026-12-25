// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Read-only MCP tools and product advisory features. Nothing here writes application data.

use serde_json::{json, Value};
use sqlx::sqlite::{SqliteConnectOptions, SqlitePoolOptions};
use sqlx::{Row, SqlitePool};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};

use crate::error::{AppError, Result};

const WRITE_VERBS: &[&str] = &[
    "add", "apply", "approve", "assign", "book", "cancel", "create", "decide", "delete", "insert", "link", "merge",
    "publish", "reject", "remove", "resolve", "revoke", "send", "submit", "update", "write",
];

#[derive(Clone)]
pub struct Tool {
    pub name: &'static str,
    pub description: &'static str,
}

pub struct Runtime {
    pool: SqlitePool,
}

impl Runtime {
    pub async fn open(database: &str) -> Result<Self> {
        if !super::killswitch::ai_enabled() {
            return Err(AppError::bad(super::killswitch::DISABLED_MESSAGE));
        }
        let options = SqliteConnectOptions::new()
            .filename(database)
            .read_only(true)
            .create_if_missing(false);
        let pool = SqlitePoolOptions::new()
            .max_connections(2)
            .connect_with(options)
            .await?;
        sqlx::query("PRAGMA query_only=ON").execute(&pool).await?;
        Ok(Self { pool })
    }

    pub fn tools(&self) -> Vec<Tool> {
        vec![
            Tool {
                name: "directory_entries",
                description: "Directory entries as id, role and initials.",
            },
            Tool {
                name: "appointments",
                description: "Appointments (ids, times; no remarks).",
            },
            Tool {
                name: "document_status",
                description: "Document status and provider-request state (no text).",
            },
            Tool {
                name: "review_queue",
                description: "Review queue items: type, date, failure reason.",
            },
            Tool {
                name: "review_queue_summary",
                description: "What is waiting in the review queue and why.",
            },
            Tool {
                name: "visit_status",
                description: "Appointment and document state for one visit.",
            },
            Tool {
                name: "missing_document_checklist",
                description: "Staff checklist of missing or incomplete documents.",
            },
            Tool {
                name: "draft_staff_note",
                description: "Draft a staff note about incomplete items. Never sent.",
            },
            Tool {
                name: "propose_change",
                description: "Record a suggested change as a proposal; nothing is applied.",
            },
        ]
    }

    pub async fn call(&self, name: &str, args: &Value) -> Result<Value> {
        if WRITE_VERBS.iter().any(|v| name.split('_').any(|p| p == *v)) && name != "propose_change" {
            return Err(AppError::bad("write-like tools are not allowed"));
        }
        match name {
            "directory_entries" => self.directory_entries(args).await,
            "appointments" => self.appointments(args).await,
            "document_status" => self.document_status(args).await,
            "review_queue" => self.review_queue(args).await,
            "review_queue_summary" => self.review_queue_summary().await,
            "visit_status" => self.visit_status(args).await,
            "missing_document_checklist" => self.missing_document_checklist().await,
            "draft_staff_note" => self.draft_staff_note().await,
            "propose_change" => Ok(json!({
                "status": "proposed_not_applied",
                "requires_human_approval": true,
                "note": "A human must apply this through the normal workflow. Nothing was changed. AI never sends messages to patients."
            })),
            _ => Err(AppError::not_found("unknown tool")),
        }
    }

    async fn directory_entries(&self, args: &Value) -> Result<Value> {
        let limit = args.get("limit").and_then(|v| v.as_i64()).unwrap_or(25).clamp(1, 100);
        let rows = sqlx::query("SELECT person_id, role, first_name, last_name FROM people ORDER BY person_id LIMIT ?")
            .bind(limit)
            .fetch_all(&self.pool)
            .await?;
        Ok(json!(rows
            .iter()
            .map(|r| json!({
                "person_id": r.get::<i64, _>("person_id"),
                "role": r.get::<String, _>("role"),
                "initials": initials(&r.get::<String, _>("first_name"), &r.get::<String, _>("last_name")),
            }))
            .collect::<Vec<_>>()))
    }

    async fn appointments(&self, args: &Value) -> Result<Value> {
        let limit = args.get("limit").and_then(|v| v.as_i64()).unwrap_or(25).clamp(1, 100);
        let rows = sqlx::query(
            "SELECT appointment_id, patient_id, provider_id, starts_at FROM appointments ORDER BY starts_at LIMIT ?",
        )
        .bind(limit)
        .fetch_all(&self.pool)
        .await?;
        Ok(json!(rows
            .iter()
            .map(|r| json!({
                "appointment_id": r.get::<String, _>("appointment_id"),
                "patient_id": r.get::<i64, _>("patient_id"),
                "provider_id": r.get::<i64, _>("provider_id"),
                "starts_at": r.get::<String, _>("starts_at"),
            }))
            .collect::<Vec<_>>()))
    }

    async fn document_status(&self, args: &Value) -> Result<Value> {
        if let Some(id) = args.get("document_id").and_then(|v| v.as_i64()) {
            let row = sqlx::query(
                "SELECT document_id, patient_id, provider_id, created_at, document_type FROM documents WHERE document_id=?",
            )
            .bind(id)
            .fetch_optional(&self.pool)
            .await?;
            let Some(row) = row else {
                return Err(AppError::not_found("unknown document"));
            };
            let req = sqlx::query("SELECT status, requested_at, decided_at FROM provider_requests WHERE document_id=?")
                .bind(id)
                .fetch_optional(&self.pool)
                .await?;
            return Ok(json!({
                "document_id": row.get::<i64, _>("document_id"),
                "patient_id": row.get::<i64, _>("patient_id"),
                "provider_id": row.get::<i64, _>("provider_id"),
                "created_at": row.get::<String, _>("created_at"),
                "document_type": row.get::<String, _>("document_type"),
                "provider_request": req.map(|r| json!({
                    "status": r.get::<String, _>("status"),
                    "requested_at": r.get::<String, _>("requested_at"),
                    "decided_at": r.get::<Option<String>, _>("decided_at"),
                })),
            }));
        }
        let rows = sqlx::query("SELECT document_id, document_type, patient_id, provider_id FROM documents ORDER BY document_id DESC LIMIT 25")
            .fetch_all(&self.pool)
            .await?;
        Ok(json!(rows
            .iter()
            .map(|r| json!({
                "document_id": r.get::<i64, _>("document_id"),
                "document_type": r.get::<String, _>("document_type"),
                "patient_id": r.get::<i64, _>("patient_id"),
                "provider_id": r.get::<i64, _>("provider_id"),
            }))
            .collect::<Vec<_>>()))
    }

    async fn review_queue(&self, args: &Value) -> Result<Value> {
        let status = args.get("status").and_then(|v| v.as_str()).unwrap_or("open");
        let limit = args.get("limit").and_then(|v| v.as_i64()).unwrap_or(25).clamp(1, 100);
        let rows = sqlx::query(
            "SELECT review_id, document_type, document_date, substr(failure_reason,1,200) AS failure_reason, status \
             FROM review_queue WHERE status=? ORDER BY review_id LIMIT ?",
        )
        .bind(status)
        .bind(limit)
        .fetch_all(&self.pool)
        .await?;
        Ok(json!(rows
            .iter()
            .map(|r| json!({
                "review_id": r.get::<i64, _>("review_id"),
                "document_type": r.get::<String, _>("document_type"),
                "document_date": r.get::<Option<String>, _>("document_date"),
                "failure_reason": r.get::<String, _>("failure_reason"),
                "status": r.get::<String, _>("status"),
            }))
            .collect::<Vec<_>>()))
    }

    async fn review_queue_summary(&self) -> Result<Value> {
        let rows = sqlx::query(
            "SELECT failure_reason, COUNT(*) AS n FROM review_queue WHERE status='open' GROUP BY failure_reason ORDER BY n DESC",
        )
        .fetch_all(&self.pool)
        .await?;
        let open: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM review_queue WHERE status='open'")
            .fetch_one(&self.pool)
            .await?;
        Ok(json!({
            "open_items": open,
            "waiting_because": rows.iter().map(|r| json!({
                "reason": r.get::<String, _>("failure_reason"),
                "count": r.get::<i64, _>("n"),
            })).collect::<Vec<_>>(),
            "advisory": "Staff decide how to file or discard each item. AI does not resolve reviews."
        }))
    }

    async fn visit_status(&self, args: &Value) -> Result<Value> {
        let appointment_id = args
            .get("appointment_id")
            .and_then(|v| v.as_str())
            .ok_or_else(|| AppError::bad("appointment_id is required"))?;
        let appt = sqlx::query("SELECT * FROM appointments WHERE appointment_id=?")
            .bind(appointment_id)
            .fetch_optional(&self.pool)
            .await?;
        let Some(appt) = appt else {
            return Err(AppError::not_found("unknown appointment"));
        };
        let patient_id: i64 = appt.get("patient_id");
        let docs = sqlx::query(
            "SELECT d.document_id, d.document_type, r.status AS request_status FROM documents d \
             LEFT JOIN provider_requests r ON r.document_id=d.document_id WHERE d.patient_id=? ORDER BY d.document_id",
        )
        .bind(patient_id)
        .fetch_all(&self.pool)
        .await?;
        Ok(json!({
            "appointment_id": appointment_id,
            "starts_at": appt.get::<String, _>("starts_at"),
            "patient_id": patient_id,
            "provider_id": appt.get::<i64, _>("provider_id"),
            "documents": docs.iter().map(|d| json!({
                "document_id": d.get::<i64, _>("document_id"),
                "document_type": d.get::<String, _>("document_type"),
                "request_status": d.get::<Option<String>, _>("request_status"),
            })).collect::<Vec<_>>(),
            "explanation": "This summarises the appointment and filed documents for staff. It is advisory only."
        }))
    }

    async fn missing_document_checklist(&self) -> Result<Value> {
        let pending = sqlx::query(
            "SELECT d.document_id, d.document_type, d.patient_id FROM documents d \
             JOIN provider_requests r ON r.document_id=d.document_id WHERE r.status='pending'",
        )
        .fetch_all(&self.pool)
        .await?;
        let reviews: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM review_queue WHERE status='open'")
            .fetch_one(&self.pool)
            .await?;
        Ok(json!({
            "pending_provider_requests": pending.iter().map(|r| json!({
                "document_id": r.get::<i64, _>("document_id"),
                "document_type": r.get::<String, _>("document_type"),
                "patient_id": r.get::<i64, _>("patient_id"),
            })).collect::<Vec<_>>(),
            "open_review_items": reviews,
            "checklist": [
                "Decide pending provider document requests",
                "File or discard open review-queue items",
                "Confirm each upcoming visit has the expected document types"
            ],
            "audience": "staff"
        }))
    }

    async fn draft_staff_note(&self) -> Result<Value> {
        let summary = self.review_queue_summary().await?;
        let missing = self.missing_document_checklist().await?;
        let note = format!(
            "Staff note (draft, not sent): {} review item(s) are waiting. Pending provider requests: {}. \
             Please review incomplete items in the console. This draft is for staff review only and is never sent automatically.",
            summary["open_items"],
            missing["pending_provider_requests"].as_array().map(|a| a.len()).unwrap_or(0)
        );
        Ok(json!({
            "draft": note,
            "sent": false,
            "audience": "staff",
            "never_sent_to_patients": true
        }))
    }
}

fn initials(first: &str, last: &str) -> String {
    let a = first.chars().next().unwrap_or('?');
    let b = last.chars().next().unwrap_or('?');
    format!("{a}{b}")
}

pub async fn run_stdio(runtime: Runtime) -> Result<()> {
    let stdin = BufReader::new(tokio::io::stdin());
    let mut lines = stdin.lines();
    let mut stdout = tokio::io::stdout();
    while let Some(line) = lines.next_line().await.map_err(|e| AppError::Internal(e.to_string()))? {
        if line.trim().is_empty() {
            continue;
        }
        let request: Value = serde_json::from_str(&line).unwrap_or(json!({}));
        let id = request.get("id").cloned().unwrap_or(Value::Null);
        let method = request.get("method").and_then(|v| v.as_str()).unwrap_or("");
        let result = match method {
            "initialize" => json!({
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "visittray", "version": "0.2.0"}
            }),
            "tools/list" => json!({
                "tools": runtime.tools().iter().map(|t| json!({
                    "name": t.name,
                    "description": t.description,
                    "inputSchema": {"type": "object"},
                    "annotations": {"readOnlyHint": true}
                })).collect::<Vec<_>>()
            }),
            "tools/call" => {
                let name = request["params"]["name"].as_str().unwrap_or("");
                let args = request["params"].get("arguments").cloned().unwrap_or(json!({}));
                match runtime.call(name, &args).await {
                    Ok(value) => json!({"content": [{"type": "text", "text": value.to_string()}]}),
                    Err(err) => json!({"isError": true, "content": [{"type": "text", "text": err.client_message()}]}),
                }
            }
            "notifications/initialized" => continue,
            _ => json!({"error": "method not found"}),
        };
        let response = json!({"jsonrpc": "2.0", "id": id, "result": result});
        stdout
            .write_all(format!("{response}\n").as_bytes())
            .await
            .map_err(|e| AppError::Internal(e.to_string()))?;
        stdout.flush().await.map_err(|e| AppError::Internal(e.to_string()))?;
    }
    Ok(())
}
