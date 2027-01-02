// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Patient communication service on SQLite. Behaviour matches the Python `Visittray`.

use std::path::Path;

use serde_json::{json, Map, Value};
use sqlx::Row;

use crate::error::{AppError, Result};
use crate::parse::{parse_int, parse_text};
use crate::store::{
    enrollment_ttl_seconds, patient_access_ttl_seconds, row_to_json, Store, READ_NOTICE, SYNTHETIC_NOTICE,
};
use crate::timeutil::{parse_date, parse_datetime, utc_now};

pub const PERSON_TEXT_FIELDS: [&str; 12] = [
    "first_name",
    "middle_name",
    "last_name",
    "suffix",
    "maiden_name",
    "street",
    "city",
    "state",
    "postal_code",
    "phone",
    "sex",
    "language",
];
pub const PERSON_FIELDS: [&str; 15] = [
    "role",
    "birth_date",
    "medical_record_number",
    "first_name",
    "middle_name",
    "last_name",
    "suffix",
    "maiden_name",
    "street",
    "city",
    "state",
    "postal_code",
    "phone",
    "sex",
    "language",
];
const PERSON_ROLES: [&str; 3] = ["patient", "provider", "both"];
pub const REVIEW_FIELDS: [&str; 7] = [
    "provider_name",
    "referred_provider",
    "patient_name",
    "patient_mrn",
    "summary",
    "document_type",
    "failure_reason",
];
const CHUNK: usize = 255;

pub const SCHEMA: &str = r#"
CREATE TABLE IF NOT EXISTS people (
    person_id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL CHECK(role IN ('patient','provider','both')),
    first_name TEXT NOT NULL DEFAULT '', middle_name TEXT NOT NULL DEFAULT '',
    last_name TEXT NOT NULL DEFAULT '', suffix TEXT NOT NULL DEFAULT '',
    maiden_name TEXT NOT NULL DEFAULT '', street TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT '',
    postal_code TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '',
    birth_date TEXT, sex TEXT NOT NULL DEFAULT '', language TEXT NOT NULL DEFAULT '',
    medical_record_number TEXT UNIQUE, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_people_name ON people(last_name, first_name);
CREATE TABLE IF NOT EXISTS specializations (
    specialization_id INTEGER PRIMARY KEY AUTOINCREMENT,
    short_name TEXT NOT NULL UNIQUE, description TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS provider_specializations (
    provider_id INTEGER NOT NULL REFERENCES people(person_id) ON DELETE CASCADE,
    specialization_id INTEGER NOT NULL REFERENCES specializations(specialization_id),
    PRIMARY KEY(provider_id, specialization_id)
);
CREATE TABLE IF NOT EXISTS appointments (
    appointment_id TEXT PRIMARY KEY,
    patient_id INTEGER NOT NULL REFERENCES people(person_id),
    provider_id INTEGER NOT NULL REFERENCES people(person_id),
    starts_at TEXT NOT NULL, remarks TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_appointments_patient ON appointments(patient_id, starts_at);
CREATE TABLE IF NOT EXISTS documents (
    document_id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES people(person_id),
    provider_id INTEGER NOT NULL REFERENCES people(person_id),
    created_at TEXT NOT NULL, document_type TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '', referring_provider TEXT NOT NULL DEFAULT '',
    other_provider TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_documents_patient ON documents(patient_id, created_at);
CREATE TABLE IF NOT EXISTS document_text (
    document_id INTEGER NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    part_number INTEGER NOT NULL, content TEXT NOT NULL, PRIMARY KEY(document_id, part_number)
);
CREATE TABLE IF NOT EXISTS provider_requests (
    document_id INTEGER PRIMARY KEY REFERENCES documents(document_id) ON DELETE CASCADE,
    requested_by INTEGER NOT NULL REFERENCES people(person_id),
    decided_by INTEGER REFERENCES people(person_id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
    requested_at TEXT NOT NULL, decided_at TEXT, decided_actor TEXT
);
CREATE TABLE IF NOT EXISTS review_queue (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_name TEXT NOT NULL DEFAULT '', referred_provider TEXT NOT NULL DEFAULT '',
    patient_name TEXT NOT NULL DEFAULT '', patient_mrn TEXT NOT NULL DEFAULT '',
    document_date TEXT, summary TEXT NOT NULL DEFAULT '', document_type TEXT NOT NULL DEFAULT '',
    failure_reason TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'open'
);
CREATE TABLE IF NOT EXISTS review_text (
    review_id INTEGER NOT NULL REFERENCES review_queue(review_id) ON DELETE CASCADE,
    part_number INTEGER NOT NULL, content TEXT NOT NULL, PRIMARY KEY(review_id, part_number)
);
"#;

#[derive(Clone)]
pub struct Visittray {
    pub store: Store,
}

impl Visittray {
    pub async fn open(database: impl AsRef<Path>) -> Result<Self> {
        let store = Store::open_without_migrate(database).await?;
        sqlx::raw_sql(SCHEMA).execute(&store.pool).await?;
        crate::migrate::apply_migrations(&store.pool).await?;
        Ok(Self { store })
    }

    async fn role_of(&self, person_id: i64) -> Result<Option<String>> {
        let row = sqlx::query("SELECT role FROM people WHERE person_id=?")
            .bind(person_id)
            .fetch_optional(&self.store.pool)
            .await?;
        Ok(row.map(|r| r.get("role")))
    }

    pub(crate) async fn require_role(&self, person_id: i64, role: &str, field: &str) -> Result<()> {
        match self.role_of(person_id).await? {
            Some(found) if found == role || found == "both" => Ok(()),
            _ => Err(AppError::bad(format!("{field} must identify a {role}"))),
        }
    }

    fn person_data(data: &Map<String, Value>) -> Result<Map<String, Value>> {
        let extra: Vec<String> = data
            .keys()
            .filter(|k| !PERSON_FIELDS.contains(&k.as_str()))
            .cloned()
            .collect();
        if !extra.is_empty() {
            let mut extra = extra;
            extra.sort();
            return Err(AppError::bad(format!(
                "Unsupported person fields: {}",
                extra.join(", ")
            )));
        }
        let role = data
            .get("role")
            .and_then(|v| v.as_str())
            .unwrap_or("patient")
            .to_string();
        if !PERSON_ROLES.contains(&role.as_str()) {
            return Err(AppError::bad("role must be patient, provider, or both"));
        }
        let mut clean = Map::new();
        for field in PERSON_TEXT_FIELDS {
            clean.insert(field.into(), json!(parse_text(data.get(field), field, 120, false)?));
        }
        if clean["first_name"].as_str().unwrap_or("").is_empty() || clean["last_name"].as_str().unwrap_or("").is_empty()
        {
            return Err(AppError::bad("first_name and last_name are required"));
        }
        clean.insert("role".into(), json!(role));
        match data.get("birth_date") {
            Some(Value::String(s)) if !s.is_empty() => {
                clean.insert("birth_date".into(), json!(parse_date(s)?));
            }
            Some(Value::Null) | None => {
                clean.insert("birth_date".into(), Value::Null);
            }
            Some(other) if other.as_str().is_none() && !other.is_null() => {
                return Err(AppError::bad("birth_date must be YYYY-MM-DD"));
            }
            Some(v) => {
                let s = v.as_str().unwrap_or("");
                if s.is_empty() {
                    clean.insert("birth_date".into(), Value::Null);
                } else {
                    clean.insert("birth_date".into(), json!(parse_date(s)?));
                }
            }
        }
        let mrn = parse_text(data.get("medical_record_number"), "medical_record_number", 64, false)?;
        clean.insert(
            "medical_record_number".into(),
            if mrn.is_empty() { Value::Null } else { json!(mrn) },
        );
        Ok(clean)
    }

    pub async fn create_person(&self, data: &Value, actor: &str) -> Result<Value> {
        let obj = data
            .as_object()
            .ok_or_else(|| AppError::bad("body must be a JSON object"))?;
        let clean = Self::person_data(obj)?;
        let now = utc_now();
        let result = sqlx::query(
            "INSERT INTO people(role,first_name,middle_name,last_name,suffix,maiden_name,street,city,state,\
             postal_code,phone,sex,language,birth_date,medical_record_number,created_at,updated_at) \
             VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        )
        .bind(clean["role"].as_str())
        .bind(clean["first_name"].as_str())
        .bind(clean["middle_name"].as_str())
        .bind(clean["last_name"].as_str())
        .bind(clean["suffix"].as_str())
        .bind(clean["maiden_name"].as_str())
        .bind(clean["street"].as_str())
        .bind(clean["city"].as_str())
        .bind(clean["state"].as_str())
        .bind(clean["postal_code"].as_str())
        .bind(clean["phone"].as_str())
        .bind(clean["sex"].as_str())
        .bind(clean["language"].as_str())
        .bind(clean["birth_date"].as_str())
        .bind(clean["medical_record_number"].as_str())
        .bind(&now)
        .bind(&now)
        .execute(&self.store.pool)
        .await?;
        let id = result.last_insert_rowid();
        self.store
            .audit(actor, "create_person", "person", Some(id.to_string()), None)
            .await?;
        let row = sqlx::query("SELECT * FROM people WHERE person_id=?")
            .bind(id)
            .fetch_one(&self.store.pool)
            .await?;
        Ok(row_to_json(&row))
    }

    pub async fn person(&self, person_id: i64, actor: &str) -> Result<Value> {
        let row = sqlx::query("SELECT * FROM people WHERE person_id=?")
            .bind(person_id)
            .fetch_optional(&self.store.pool)
            .await?;
        let Some(row) = row else {
            return Err(AppError::not_found(format!("No person found for id {person_id}")));
        };
        self.store
            .audit(actor, "read_person", "person", Some(person_id.to_string()), None)
            .await?;
        Ok(row_to_json(&row))
    }

    pub async fn search_people(
        &self,
        actor: &str,
        role: Option<&str>,
        first_name: &str,
        last_name: &str,
        mrn: &str,
        limit: &Value,
    ) -> Result<Vec<Value>> {
        let limit = parse_int(limit, "limit", Some(1), Some(200))?;
        let role = role.unwrap_or("");
        if !role.is_empty() && role != "patient" && role != "provider" {
            return Err(AppError::bad("role filter must be patient or provider"));
        }
        let f = parse_text(Some(&json!(first_name)), "first_name", 100, false)?;
        let la = parse_text(Some(&json!(last_name)), "last_name", 100, false)?;
        let m = parse_text(Some(&json!(mrn)), "mrn", 100, false)?;
        let rows = sqlx::query(
            "SELECT * FROM people WHERE (?='' OR role=? OR role='both') AND (?='' OR first_name LIKE ?) \
             AND (?='' OR last_name LIKE ?) AND (?='' OR medical_record_number LIKE ?) \
             ORDER BY last_name, first_name LIMIT ?",
        )
        .bind(role)
        .bind(role)
        .bind(&f)
        .bind(format!("%{f}%"))
        .bind(&la)
        .bind(format!("%{la}%"))
        .bind(&m)
        .bind(format!("%{m}%"))
        .bind(limit)
        .fetch_all(&self.store.pool)
        .await?;
        self.store
            .audit(
                actor,
                "search_people",
                "person",
                None,
                Some(json!({"results": rows.len()})),
            )
            .await?;
        Ok(rows.iter().map(row_to_json).collect())
    }

    pub async fn add_specialization(&self, short_name: &Value, description: &Value, actor: &str) -> Result<Value> {
        let short = parse_text(Some(short_name), "short_name", 40, true)?;
        let desc = parse_text(Some(description), "description", 500, false)?;
        let result = sqlx::query("INSERT INTO specializations(short_name,description) VALUES(?,?)")
            .bind(&short)
            .bind(&desc)
            .execute(&self.store.pool)
            .await?;
        let id = result.last_insert_rowid();
        self.store
            .audit(
                actor,
                "add_specialization",
                "specialization",
                Some(id.to_string()),
                None,
            )
            .await?;
        let row = sqlx::query("SELECT * FROM specializations WHERE specialization_id=?")
            .bind(id)
            .fetch_one(&self.store.pool)
            .await?;
        Ok(row_to_json(&row))
    }

    pub async fn assign_specialization(&self, provider_id: i64, specialization_id: i64, actor: &str) -> Result<Value> {
        self.require_role(provider_id, "provider", "provider_id").await?;
        let found = sqlx::query("SELECT 1 FROM specializations WHERE specialization_id=?")
            .bind(specialization_id)
            .fetch_optional(&self.store.pool)
            .await?;
        if found.is_none() {
            return Err(AppError::not_found(format!(
                "Unknown specialization {specialization_id}"
            )));
        }
        sqlx::query("INSERT INTO provider_specializations VALUES(?,?)")
            .bind(provider_id)
            .bind(specialization_id)
            .execute(&self.store.pool)
            .await?;
        self.store
            .audit(
                actor,
                "assign_specialization",
                "person",
                Some(provider_id.to_string()),
                Some(json!({"specialization_id": specialization_id})),
            )
            .await?;
        Ok(json!({"provider_id": provider_id, "specialization_id": specialization_id}))
    }

    pub async fn create_appointment(&self, data: &Value, actor: &str) -> Result<Value> {
        let obj = data
            .as_object()
            .ok_or_else(|| AppError::bad("body must be a JSON object"))?;
        let appointment_id = parse_text(obj.get("appointment_id"), "appointment_id", 64, true)?;
        let starts_raw = obj.get("starts_at").and_then(|v| v.as_str()).unwrap_or("");
        if starts_raw.is_empty() {
            return Err(AppError::bad("starts_at is required"));
        }
        let starts = parse_datetime(starts_raw, "starts_at")?;
        let patient_id = parse_int(
            obj.get("patient_id").unwrap_or(&Value::Null),
            "patient_id",
            Some(1),
            None,
        )?;
        let provider_id = parse_int(
            obj.get("provider_id").unwrap_or(&Value::Null),
            "provider_id",
            Some(1),
            None,
        )?;
        self.require_role(patient_id, "patient", "patient_id").await?;
        self.require_role(provider_id, "provider", "provider_id").await?;
        let remarks = parse_text(obj.get("remarks"), "remarks", 2000, false)?;
        sqlx::query("INSERT INTO appointments VALUES(?,?,?,?,?,?)")
            .bind(&appointment_id)
            .bind(patient_id)
            .bind(provider_id)
            .bind(&starts)
            .bind(&remarks)
            .bind(utc_now())
            .execute(&self.store.pool)
            .await?;
        self.store
            .audit(
                actor,
                "create_appointment",
                "appointment",
                Some(appointment_id.clone()),
                None,
            )
            .await?;
        let row = sqlx::query("SELECT * FROM appointments WHERE appointment_id=?")
            .bind(&appointment_id)
            .fetch_one(&self.store.pool)
            .await?;
        Ok(row_to_json(&row))
    }

    pub async fn list_appointments(
        &self,
        actor: &str,
        patient_id: Option<i64>,
        provider_id: Option<i64>,
        limit: &Value,
    ) -> Result<Vec<Value>> {
        let limit = parse_int(limit, "limit", Some(1), Some(1000))?;
        let rows = sqlx::query(
            "SELECT * FROM appointments WHERE (? IS NULL OR patient_id=?) AND (? IS NULL OR provider_id=?) \
             ORDER BY starts_at LIMIT ?",
        )
        .bind(patient_id)
        .bind(patient_id)
        .bind(provider_id)
        .bind(provider_id)
        .bind(limit)
        .fetch_all(&self.store.pool)
        .await?;
        self.store
            .audit(
                actor,
                "list_appointments",
                "appointment",
                None,
                Some(json!({"results": rows.len()})),
            )
            .await?;
        Ok(rows.iter().map(row_to_json).collect())
    }

    async fn document(&self, document_id: i64) -> Result<Value> {
        let row = sqlx::query("SELECT * FROM documents WHERE document_id=?")
            .bind(document_id)
            .fetch_optional(&self.store.pool)
            .await?;
        let Some(row) = row else {
            return Err(AppError::not_found(format!("No document found for id {document_id}")));
        };
        let mut result = row_to_json(&row);
        let parts = sqlx::query("SELECT content FROM document_text WHERE document_id=? ORDER BY part_number")
            .bind(document_id)
            .fetch_all(&self.store.pool)
            .await?;
        let text: String = parts.iter().map(|r| r.get::<String, _>("content")).collect();
        result["text"] = json!(text);
        let req = sqlx::query("SELECT * FROM provider_requests WHERE document_id=?")
            .bind(document_id)
            .fetch_optional(&self.store.pool)
            .await?;
        result["request"] = req.map(|r| row_to_json(&r)).unwrap_or(Value::Null);
        Ok(result)
    }

    pub async fn create_document(&self, data: &Value, actor: &str) -> Result<Value> {
        let obj = data
            .as_object()
            .ok_or_else(|| AppError::bad("body must be a JSON object"))?;
        let patient_id = parse_int(
            obj.get("patient_id").unwrap_or(&Value::Null),
            "patient_id",
            Some(1),
            None,
        )?;
        let provider_id = parse_int(
            obj.get("provider_id").unwrap_or(&Value::Null),
            "provider_id",
            Some(1),
            None,
        )?;
        let doc_type = parse_text(obj.get("document_type"), "document_type", 64, true)?;
        let doc_date = match obj.get("created_at").and_then(|v| v.as_str()) {
            Some(s) if !s.is_empty() => parse_datetime(s, "created_at")?,
            _ => utc_now(),
        };
        let text = parse_text(obj.get("text"), "text", 200_000, false)?;
        self.require_role(patient_id, "patient", "patient_id").await?;
        self.require_role(provider_id, "provider", "provider_id").await?;
        let requested_by = match obj.get("requested_by") {
            None | Some(Value::Null) => None,
            Some(v) => {
                let id = parse_int(v, "requested_by", Some(1), None)?;
                self.require_role(id, "provider", "requested_by").await?;
                Some(id)
            }
        };
        let result = sqlx::query(
            "INSERT INTO documents(patient_id,provider_id,created_at,document_type,summary,referring_provider,\
             other_provider,visibility) VALUES(?,?,?,?,?,?,?,?)",
        )
        .bind(patient_id)
        .bind(provider_id)
        .bind(&doc_date)
        .bind(&doc_type)
        .bind(parse_text(obj.get("summary"), "summary", 2000, false)?)
        .bind(parse_text(
            obj.get("referring_provider"),
            "referring_provider",
            200,
            false,
        )?)
        .bind(parse_text(obj.get("other_provider"), "other_provider", 200, false)?)
        .bind(if doc_type == "patient-message" || doc_type == "patient-check-in" {
            "patient"
        } else {
            "staff"
        })
        .execute(&self.store.pool)
        .await?;
        let doc_id = result.last_insert_rowid();
        for (n, chunk) in chunks(&text) {
            sqlx::query("INSERT INTO document_text(document_id,part_number,content) VALUES(?,?,?)")
                .bind(doc_id)
                .bind(n)
                .bind(chunk)
                .execute(&self.store.pool)
                .await?;
        }
        if let Some(requested_by) = requested_by {
            sqlx::query("INSERT INTO provider_requests(document_id,requested_by,requested_at) VALUES(?,?,?)")
                .bind(doc_id)
                .bind(requested_by)
                .bind(utc_now())
                .execute(&self.store.pool)
                .await?;
        }
        self.store
            .audit(actor, "create_document", "document", Some(doc_id.to_string()), None)
            .await?;
        self.document(doc_id).await
    }

    pub async fn get_document(&self, document_id: i64, actor: &str) -> Result<Value> {
        let doc = self.document(document_id).await?;
        self.store
            .audit(actor, "read_document", "document", Some(document_id.to_string()), None)
            .await?;
        Ok(doc)
    }

    pub async fn list_documents(
        &self,
        actor: &str,
        patient_id: Option<i64>,
        provider_id: Option<i64>,
        limit: &Value,
    ) -> Result<Vec<Value>> {
        self.list_documents_filtered(actor, patient_id, provider_id, limit, false)
            .await
    }

    pub async fn list_documents_filtered(
        &self,
        actor: &str,
        patient_id: Option<i64>,
        provider_id: Option<i64>,
        limit: &Value,
        released_only: bool,
    ) -> Result<Vec<Value>> {
        let limit = parse_int(limit, "limit", Some(1), Some(500))?;
        let ids = sqlx::query(
            "SELECT document_id FROM documents WHERE (? IS NULL OR patient_id=?) AND (? IS NULL OR provider_id=?) \
             AND (?=0 OR visibility='patient') ORDER BY created_at DESC LIMIT ?",
        )
        .bind(patient_id)
        .bind(patient_id)
        .bind(provider_id)
        .bind(provider_id)
        .bind(if released_only { 1 } else { 0 })
        .bind(limit)
        .fetch_all(&self.store.pool)
        .await?;
        let mut docs = Vec::new();
        for row in ids {
            docs.push(self.document(row.get("document_id")).await?);
        }
        self.store
            .audit(
                actor,
                "list_documents",
                "document",
                None,
                Some(json!({"results": docs.len()})),
            )
            .await?;
        Ok(docs)
    }

    pub async fn decide_request(
        &self,
        document_id: i64,
        decision: &Value,
        decided_by: i64,
        actor: &str,
    ) -> Result<Value> {
        let decision = decision.as_str().unwrap_or("");
        if decision != "approved" && decision != "rejected" {
            return Err(AppError::bad("decision must be approved or rejected"));
        }
        self.require_role(decided_by, "provider", "decided_by").await?;
        let result = sqlx::query(
            "UPDATE provider_requests SET status=?, decided_by=?, decided_at=?, decided_actor=? \
             WHERE document_id=? AND status='pending'",
        )
        .bind(decision)
        .bind(decided_by)
        .bind(utc_now())
        .bind(actor)
        .bind(document_id)
        .execute(&self.store.pool)
        .await?;
        if result.rows_affected() == 0 {
            return Err(AppError::not_found("No pending provider request for this document"));
        }
        self.store
            .audit(
                actor,
                "decide_request",
                "document",
                Some(document_id.to_string()),
                Some(json!({"decision": decision})),
            )
            .await?;
        let row = sqlx::query("SELECT * FROM provider_requests WHERE document_id=?")
            .bind(document_id)
            .fetch_one(&self.store.pool)
            .await?;
        Ok(row_to_json(&row))
    }

    async fn review(&self, review_id: i64) -> Result<Value> {
        let row = sqlx::query("SELECT * FROM review_queue WHERE review_id=?")
            .bind(review_id)
            .fetch_optional(&self.store.pool)
            .await?;
        let Some(row) = row else {
            return Err(AppError::not_found(format!("No review found for id {review_id}")));
        };
        let mut result = row_to_json(&row);
        let parts = sqlx::query("SELECT content FROM review_text WHERE review_id=? ORDER BY part_number")
            .bind(review_id)
            .fetch_all(&self.store.pool)
            .await?;
        let text: String = parts.iter().map(|r| r.get::<String, _>("content")).collect();
        result["text"] = json!(text);
        Ok(result)
    }

    pub async fn add_review(&self, data: &Value, actor: &str) -> Result<Value> {
        let obj = data
            .as_object()
            .ok_or_else(|| AppError::bad("body must be a JSON object"))?;
        let extra: Vec<String> = obj
            .keys()
            .filter(|k| !REVIEW_FIELDS.contains(&k.as_str()) && *k != "document_date" && *k != "text")
            .cloned()
            .collect();
        if !extra.is_empty() {
            let mut extra = extra;
            extra.sort();
            return Err(AppError::bad(format!(
                "Unsupported review fields: {}",
                extra.join(", ")
            )));
        }
        let mut values = Map::new();
        for field in REVIEW_FIELDS {
            values.insert(field.into(), json!(parse_text(obj.get(field), field, 2000, false)?));
        }
        let doc_date = match obj.get("document_date").and_then(|v| v.as_str()) {
            Some(s) if !s.is_empty() => Some(parse_datetime(s, "document_date")?),
            _ => None,
        };
        let text = parse_text(obj.get("text"), "text", 200_000, false)?;
        let result = sqlx::query(
            "INSERT INTO review_queue(provider_name,referred_provider,patient_name,patient_mrn,summary,\
             document_type,failure_reason,document_date) VALUES(?,?,?,?,?,?,?,?)",
        )
        .bind(values["provider_name"].as_str())
        .bind(values["referred_provider"].as_str())
        .bind(values["patient_name"].as_str())
        .bind(values["patient_mrn"].as_str())
        .bind(values["summary"].as_str())
        .bind(values["document_type"].as_str())
        .bind(values["failure_reason"].as_str())
        .bind(doc_date)
        .execute(&self.store.pool)
        .await?;
        let rid = result.last_insert_rowid();
        for (n, chunk) in chunks(&text) {
            sqlx::query("INSERT INTO review_text(review_id,part_number,content) VALUES(?,?,?)")
                .bind(rid)
                .bind(n)
                .bind(chunk)
                .execute(&self.store.pool)
                .await?;
        }
        self.store
            .audit(actor, "queue_review", "review", Some(rid.to_string()), None)
            .await?;
        self.review(rid).await
    }

    pub async fn get_review(&self, review_id: i64, actor: &str) -> Result<Value> {
        let review = self.review(review_id).await?;
        self.store
            .audit(actor, "read_review", "review", Some(review_id.to_string()), None)
            .await?;
        Ok(review)
    }

    pub async fn list_reviews(&self, actor: &str, status: &str, limit: &Value) -> Result<Vec<Value>> {
        if status != "open" && status != "resolved" {
            return Err(AppError::bad("status must be open or resolved"));
        }
        let limit = parse_int(limit, "limit", Some(1), Some(500))?;
        let ids = sqlx::query("SELECT review_id FROM review_queue WHERE status=? ORDER BY review_id LIMIT ?")
            .bind(status)
            .bind(limit)
            .fetch_all(&self.store.pool)
            .await?;
        let mut reviews = Vec::new();
        for row in ids {
            reviews.push(self.review(row.get("review_id")).await?);
        }
        self.store
            .audit(
                actor,
                "list_reviews",
                "review",
                None,
                Some(json!({"results": reviews.len()})),
            )
            .await?;
        Ok(reviews)
    }

    pub async fn resolve_review(&self, review_id: i64, actor: &str) -> Result<Value> {
        let result = sqlx::query("UPDATE review_queue SET status='resolved' WHERE review_id=?")
            .bind(review_id)
            .execute(&self.store.pool)
            .await?;
        if result.rows_affected() == 0 {
            return Err(AppError::not_found(format!("No review found for id {review_id}")));
        }
        self.store
            .audit(actor, "resolve_review", "review", Some(review_id.to_string()), None)
            .await?;
        self.review(review_id).await
    }

    pub async fn create_enrollment(&self, person_id: i64, actor: &str, ttl_hours: Option<i64>) -> Result<Value> {
        self.require_role(person_id, "patient", "person_id").await?;
        let hours = match ttl_hours {
            Some(h) if (1..=168).contains(&h) => h,
            Some(_) => return Err(AppError::bad("ttl_hours must be >= 1")),
            None => enrollment_ttl_seconds() / 3600,
        };
        const ALPHABET: &[u8] = b"ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
        let mut raw = [0u8; 12];
        rand::RngCore::fill_bytes(&mut rand::thread_rng(), &mut raw);
        let chars: String = raw
            .iter()
            .map(|b| ALPHABET[(*b as usize) % ALPHABET.len()] as char)
            .collect();
        let code = format!("{}-{}-{}", &chars[0..4], &chars[4..8], &chars[8..12]);
        let now = utc_now();
        let expires = crate::timeutil::add_seconds(&now, hours * 3600);
        let result = sqlx::query(
            "INSERT INTO enrollment_codes(code_sha256,person_id,created_by,created_at,expires_at) VALUES(?,?,?,?,?)",
        )
        .bind(Store::digest(&chars))
        .bind(person_id)
        .bind(actor)
        .bind(&now)
        .bind(&expires)
        .execute(&self.store.pool)
        .await?;
        self.store
            .audit(
                actor,
                "create_enrollment",
                "enrollment",
                Some(result.last_insert_rowid().to_string()),
                Some(json!({"person_id": person_id})),
            )
            .await?;
        Ok(json!({
            "enrollment_id": result.last_insert_rowid(),
            "code": code,
            "expires_at": expires,
            "person_id": person_id,
            "notice": SYNTHETIC_NOTICE,
        }))
    }

    pub async fn enroll(&self, code: &Value, device_label: &Value) -> Result<Value> {
        let presented = parse_text(Some(code), "code", 32, true)?
            .to_uppercase()
            .replace(['-', ' '], "");
        let label = parse_text(Some(device_label), "device_label", 80, false)?;
        let digest = Store::digest(&presented);
        let now = utc_now();
        let row = sqlx::query("SELECT * FROM enrollment_codes WHERE code_sha256=?")
            .bind(&digest)
            .fetch_optional(&self.store.pool)
            .await?;
        let Some(row) = row else {
            self.store
                .audit(
                    "anonymous",
                    "enroll_failed",
                    "enrollment",
                    None,
                    Some(json!({"reason": "unknown"})),
                )
                .await?;
            return Err(AppError::bad("enrollment code is invalid or expired"));
        };
        let used: Option<String> = row.get("used_at");
        let expires: String = row.get("expires_at");
        let attempts: i64 = row.get("attempts");
        let code_id: i64 = row.get("code_id");
        let person_id: i64 = row.get("person_id");
        if used.is_some() || expires <= now || attempts >= 5 {
            sqlx::query("UPDATE enrollment_codes SET attempts=attempts+1 WHERE code_id=?")
                .bind(code_id)
                .execute(&self.store.pool)
                .await?;
            self.store
                .audit(
                    "anonymous",
                    "enroll_failed",
                    "enrollment",
                    Some(code_id.to_string()),
                    Some(json!({"reason": "unusable"})),
                )
                .await?;
            return Err(AppError::bad("enrollment code is invalid or expired"));
        }
        match self.role_of(person_id).await? {
            Some(role) if role == "patient" || role == "both" => {}
            _ => return Err(AppError::bad("enrollment code is invalid or expired")),
        }
        sqlx::query("UPDATE enrollment_codes SET used_at=? WHERE code_id=?")
            .bind(&now)
            .bind(code_id)
            .execute(&self.store.pool)
            .await?;
        let actor = format!("patient-{person_id}");
        self.store
            .audit(&actor, "enroll", "person", Some(person_id.to_string()), None)
            .await?;
        let mut chain_raw = [0u8; 16];
        rand::RngCore::fill_bytes(&mut rand::thread_rng(), &mut chain_raw);
        let chain_id = hex::encode(chain_raw);
        let refresh = self
            .store
            .create_token_ex(
                &actor,
                "write",
                "patient",
                Some(person_id),
                "refresh",
                None,
                &chain_id,
                &label,
                &actor,
            )
            .await?;
        let refresh_row = self.store.lookup_refresh(&refresh).await?;
        let parent = refresh_row
            .as_ref()
            .and_then(|v| v.get("token_id"))
            .and_then(|v| v.as_i64());
        let access = self
            .store
            .create_token_ex(
                &actor,
                "write",
                "patient",
                Some(person_id),
                "access",
                parent,
                &chain_id,
                &label,
                &actor,
            )
            .await?;
        Ok(json!({
            "access_token": access,
            "refresh_token": refresh,
            "expires_in": patient_access_ttl_seconds(),
            "person_id": person_id,
            "notice": READ_NOTICE,
            "synthetic_notice": SYNTHETIC_NOTICE,
        }))
    }

    pub async fn refresh_session(&self, refresh_token: &Value) -> Result<Value> {
        let token = parse_text(Some(refresh_token), "refresh_token", 256, true)?;
        let Some(row) = self.store.lookup_refresh(&token).await? else {
            return Err(AppError::bad("refresh token is invalid"));
        };
        let now = utc_now();
        let actor = row.get("actor").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let chain_id = row.get("chain_id").and_then(|v| v.as_str()).unwrap_or("").to_string();
        if row.get("revoked_at").map(|v| !v.is_null()).unwrap_or(false) {
            self.store
                .revoke_chain(&chain_id, &actor, "token.reuse_detected")
                .await?;
            return Err(AppError::bad("refresh token is invalid"));
        }
        if let Some(exp) = row.get("expires_at").and_then(|v| v.as_str()) {
            if exp <= now.as_str() {
                return Err(AppError::bad("refresh token is invalid"));
            }
        }
        let token_id = row.get("token_id").and_then(|v| v.as_i64()).unwrap_or(0);
        sqlx::query("UPDATE api_tokens SET revoked_at=? WHERE token_id=?")
            .bind(&now)
            .bind(token_id)
            .execute(&self.store.pool)
            .await?;
        sqlx::query(
            "UPDATE api_tokens SET revoked_at=? WHERE chain_id=? AND token_kind='access' AND revoked_at IS NULL",
        )
        .bind(&now)
        .bind(&chain_id)
        .execute(&self.store.pool)
        .await?;
        self.store
            .audit(&actor, "refresh_token", "api_token", Some(token_id.to_string()), None)
            .await?;
        let role = row.get("role").and_then(|v| v.as_str()).unwrap_or("write");
        let principal_type = row.get("principal_type").and_then(|v| v.as_str()).unwrap_or("patient");
        let subject = row.get("subject_person_id").and_then(|v| v.as_i64());
        let label = row.get("device_label").and_then(|v| v.as_str()).unwrap_or("");
        let new_refresh = self
            .store
            .create_token_ex(
                &actor,
                role,
                principal_type,
                subject,
                "refresh",
                Some(token_id),
                &chain_id,
                label,
                &actor,
            )
            .await?;
        let new_row = self.store.lookup_refresh(&new_refresh).await?;
        let parent = new_row
            .as_ref()
            .and_then(|v| v.get("token_id"))
            .and_then(|v| v.as_i64());
        let access = self
            .store
            .create_token_ex(
                &actor,
                role,
                principal_type,
                subject,
                "access",
                parent,
                &chain_id,
                label,
                &actor,
            )
            .await?;
        Ok(json!({
            "access_token": access,
            "refresh_token": new_refresh,
            "expires_in": patient_access_ttl_seconds(),
            "person_id": subject,
            "notice": READ_NOTICE,
        }))
    }

    pub async fn logout(&self, chain_id: &str, actor: &str) -> Result<Value> {
        self.store.revoke_chain(chain_id, actor, "logout").await?;
        Ok(json!({"revoked": true}))
    }

    pub fn me(principal: &crate::store::Principal) -> Value {
        json!({
            "actor": principal.actor,
            "role": principal.role,
            "principal_type": principal.principal_type,
            "subject_person_id": principal.subject_person_id,
            "expires_at": principal.expires_at,
            "token_id": principal.token_id,
        })
    }

    pub async fn document_owner(&self, document_id: i64) -> Result<i64> {
        let row = sqlx::query("SELECT patient_id, visibility FROM documents WHERE document_id=?")
            .bind(document_id)
            .fetch_optional(&self.store.pool)
            .await?;
        row.map(|r| r.get("patient_id"))
            .ok_or_else(|| AppError::not_found(format!("No document found for id {document_id}")))
    }

    pub async fn document_visibility(&self, document_id: i64) -> Result<String> {
        let row = sqlx::query("SELECT visibility FROM documents WHERE document_id=?")
            .bind(document_id)
            .fetch_optional(&self.store.pool)
            .await?;
        row.map(|r| r.get("visibility"))
            .ok_or_else(|| AppError::not_found(format!("No document found for id {document_id}")))
    }

    pub async fn record_read_event(
        &self,
        document_id: i64,
        patient_id: i64,
        data: &Value,
        actor: &str,
    ) -> Result<Value> {
        let event_id = parse_text(data.get("event_id"), "event_id", 80, true)?;
        let _ = parse_text(data.get("session_id"), "session_id", 80, false)?;
        let _ = parse_text(data.get("client"), "client", 80, false)?;
        let scroll = match data.get("scroll_pct") {
            None | Some(Value::Null) => 0,
            Some(v) => parse_int(v, "scroll_pct", Some(0), Some(100))?,
        };
        let dwell = match data.get("dwell_seconds") {
            None | Some(Value::Null) => 0,
            Some(v) => parse_int(v, "dwell_seconds", Some(0), Some(3600))?,
        };
        if self.document_owner(document_id).await? != patient_id {
            return Err(AppError::not_found(format!("No document found for id {document_id}")));
        }
        let now = utc_now();
        let existing = sqlx::query("SELECT event_id FROM read_event_ids WHERE event_id=?")
            .bind(&event_id)
            .fetch_optional(&self.store.pool)
            .await?;
        let current = sqlx::query("SELECT * FROM document_reads WHERE document_id=? AND patient_id=?")
            .bind(document_id)
            .bind(patient_id)
            .fetch_optional(&self.store.pool)
            .await?;
        if existing.is_some() {
            let mut stored = current.map(|r| row_to_json_owned(&r)).unwrap_or_else(|| {
                json!({
                    "document_id": document_id, "patient_id": patient_id, "first_read_at": now,
                    "last_read_at": now, "read_count": 0, "max_scroll_pct": 0, "dwell_seconds": 0
                })
            });
            stored["recorded"] = json!(true);
            stored["duplicate"] = json!(true);
            stored["notice"] = json!(READ_NOTICE);
            stored["synthetic_notice"] = json!(SYNTHETIC_NOTICE);
            return Ok(stored);
        }
        sqlx::query("INSERT INTO read_event_ids(event_id, received_at) VALUES(?,?)")
            .bind(&event_id)
            .bind(&now)
            .execute(&self.store.pool)
            .await?;
        if current.is_none() {
            sqlx::query(
                "INSERT INTO document_reads(document_id,patient_id,first_read_at,last_read_at,read_count,max_scroll_pct,dwell_seconds) VALUES(?,?,?,?,1,?,?)",
            )
            .bind(document_id)
            .bind(patient_id)
            .bind(&now)
            .bind(&now)
            .bind(scroll)
            .bind(dwell)
            .execute(&self.store.pool)
            .await?;
        } else {
            sqlx::query(
                "UPDATE document_reads SET last_read_at=?, read_count=read_count+1, max_scroll_pct=MAX(max_scroll_pct, ?), dwell_seconds=dwell_seconds+? WHERE document_id=? AND patient_id=?",
            )
            .bind(&now)
            .bind(scroll)
            .bind(dwell)
            .bind(document_id)
            .bind(patient_id)
            .execute(&self.store.pool)
            .await?;
        }
        self.store
            .audit(
                actor,
                "read_event",
                "document",
                Some(document_id.to_string()),
                Some(json!({"patient_id": patient_id, "scroll_pct": scroll, "dwell_seconds": dwell})),
            )
            .await?;
        let stored_row = sqlx::query("SELECT * FROM document_reads WHERE document_id=? AND patient_id=?")
            .bind(document_id)
            .bind(patient_id)
            .fetch_one(&self.store.pool)
            .await?;
        let mut stored = row_to_json_owned(&stored_row);
        stored["recorded"] = json!(true);
        stored["duplicate"] = json!(false);
        stored["notice"] = json!(READ_NOTICE);
        stored["synthetic_notice"] = json!(SYNTHETIC_NOTICE);
        Ok(stored)
    }

    pub async fn engagement(&self, patient_id: i64, actor: &str) -> Result<Value> {
        if self.role_of(patient_id).await?.is_none() {
            return Err(AppError::not_found(format!("No person found for id {patient_id}")));
        }
        let rows = sqlx::query(
            "SELECT document_id, patient_id, first_read_at, last_read_at, read_count, max_scroll_pct, dwell_seconds FROM document_reads WHERE patient_id=? ORDER BY last_read_at DESC",
        )
        .bind(patient_id)
        .fetch_all(&self.store.pool)
        .await?;
        self.store
            .audit(
                actor,
                "read_engagement",
                "person",
                Some(patient_id.to_string()),
                Some(json!({"results": rows.len()})),
            )
            .await?;
        Ok(json!({
            "patient_id": patient_id,
            "documents": rows.iter().map(row_to_json_owned).collect::<Vec<_>>(),
            "notice": READ_NOTICE,
            "synthetic_notice": SYNTHETIC_NOTICE,
        }))
    }
}

fn row_to_json_owned(row: &sqlx::sqlite::SqliteRow) -> Value {
    crate::store::row_to_json(row)
}

fn chunks(text: &str) -> Vec<(i64, String)> {
    if text.is_empty() {
        return Vec::new();
    }
    text.chars()
        .collect::<Vec<_>>()
        .chunks(CHUNK)
        .enumerate()
        .map(|(i, c)| ((i as i64) + 1, c.iter().collect()))
        .collect()
}
