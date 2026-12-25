// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! SQLite store: connections, API tokens and the audit log.

use std::path::{Path, PathBuf};

use rand::RngCore;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use sqlx::sqlite::{SqliteConnectOptions, SqlitePoolOptions, SqliteRow};
use sqlx::{Column, Row, SqlitePool};

use crate::error::{AppError, Result};
use crate::parse::{parse_int, scrub};
use crate::timeutil::utc_now;

pub const ROLES: [&str; 3] = ["read", "write", "admin"];
pub const MAX_BODY_BYTES: usize = 1_048_576;
pub const LOOPBACK_HOSTS: [&str; 3] = ["127.0.0.1", "localhost", "::1"];

const ACTOR_RE: &str = r"^[A-Za-z0-9._@-]{1,64}$";

pub const CORE_SCHEMA: &str = r#"
CREATE TABLE IF NOT EXISTS api_tokens (
    token_id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('read','write','admin')),
    token_sha256 TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT,
    details TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_audit_entity ON audit_log(entity_type, entity_id);
"#;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Principal {
    pub actor: String,
    pub role: String,
    pub token_id: i64,
}

impl Principal {
    pub fn has(&self, role: &str) -> bool {
        role_index(&self.role) >= role_index(role)
    }

    pub fn require(&self, role: &str) -> Result<()> {
        if self.has(role) {
            Ok(())
        } else {
            Err(AppError::forbidden(format!("role '{role}' required")))
        }
    }
}

pub fn role_index(role: &str) -> usize {
    ROLES.iter().position(|r| *r == role).unwrap_or(0)
}

#[derive(Clone)]
pub struct Store {
    pub pool: SqlitePool,
    pub database: PathBuf,
}

impl Store {
    pub async fn open(database: impl AsRef<Path>) -> Result<Self> {
        let database = database.as_ref().to_path_buf();
        let options = SqliteConnectOptions::new()
            .filename(&database)
            .create_if_missing(true)
            .foreign_keys(true)
            .busy_timeout(std::time::Duration::from_secs(20));
        let pool = SqlitePoolOptions::new()
            .max_connections(8)
            .connect_with(options)
            .await?;
        sqlx::raw_sql(CORE_SCHEMA).execute(&pool).await?;
        Ok(Self { pool, database })
    }

    pub async fn audit(
        &self,
        actor: &str,
        action: &str,
        entity_type: &str,
        entity_id: Option<String>,
        details: Option<Value>,
    ) -> Result<()> {
        let details = details.unwrap_or_else(|| json!({}));
        let clean = scrub(&details);
        let encoded = serde_json::to_string(&sort_json(&clean)).unwrap_or_else(|_| "{}".into());
        sqlx::query("INSERT INTO audit_log(actor,action,entity_type,entity_id,details,created_at) VALUES(?,?,?,?,?,?)")
            .bind(actor)
            .bind(action)
            .bind(entity_type)
            .bind(entity_id)
            .bind(encoded)
            .bind(utc_now())
            .execute(&self.pool)
            .await?;
        Ok(())
    }

    pub async fn audit_events(
        &self,
        entity_type: Option<&str>,
        entity_id: Option<&str>,
        limit: &Value,
    ) -> Result<Vec<Value>> {
        let limit = parse_int(limit, "limit", Some(1), Some(1000))?;
        let rows = if let Some(entity_type) = entity_type {
            if let Some(entity_id) = entity_id {
                sqlx::query(
                    "SELECT * FROM audit_log WHERE entity_type=? AND entity_id=? ORDER BY event_id DESC LIMIT ?",
                )
                .bind(entity_type)
                .bind(entity_id)
                .bind(limit)
                .fetch_all(&self.pool)
                .await?
            } else {
                sqlx::query("SELECT * FROM audit_log WHERE entity_type=? ORDER BY event_id DESC LIMIT ?")
                    .bind(entity_type)
                    .bind(limit)
                    .fetch_all(&self.pool)
                    .await?
            }
        } else {
            sqlx::query("SELECT * FROM audit_log ORDER BY event_id DESC LIMIT ?")
                .bind(limit)
                .fetch_all(&self.pool)
                .await?
        };
        let mut out = Vec::new();
        for row in rows {
            let mut obj = row_to_json(&row);
            if let Some(details) = obj.get("details").and_then(|v| v.as_str()) {
                obj["details"] = serde_json::from_str(details).unwrap_or(json!({}));
            }
            out.push(obj);
        }
        Ok(out)
    }

    pub fn digest(token: &str) -> String {
        hex::encode(Sha256::digest(token.as_bytes()))
    }

    pub async fn create_token(&self, actor: &str, role: &str) -> Result<String> {
        let actor_re = regex::Regex::new(ACTOR_RE).expect("actor regex");
        if !actor_re.is_match(actor) {
            return Err(AppError::bad("actor must be 1-64 characters of A-Z a-z 0-9 . _ @ -"));
        }
        if !ROLES.contains(&role) {
            return Err(AppError::bad(format!("role must be one of {}", ROLES.join(", "))));
        }
        let mut bytes = [0u8; 32];
        rand::thread_rng().fill_bytes(&mut bytes);
        let token = base64::Engine::encode(&base64::engine::general_purpose::URL_SAFE_NO_PAD, bytes);
        let result = sqlx::query("INSERT INTO api_tokens(actor,role,token_sha256,created_at) VALUES(?,?,?,?)")
            .bind(actor)
            .bind(role)
            .bind(Self::digest(&token))
            .bind(utc_now())
            .execute(&self.pool)
            .await?;
        self.audit(
            "cli",
            "create_token",
            "api_token",
            Some(result.last_insert_rowid().to_string()),
            Some(json!({"actor": actor, "role": role})),
        )
        .await?;
        Ok(token)
    }

    pub async fn revoke_token(&self, token_id: i64) -> Result<()> {
        let result = sqlx::query("UPDATE api_tokens SET revoked_at=? WHERE token_id=? AND revoked_at IS NULL")
            .bind(utc_now())
            .bind(token_id)
            .execute(&self.pool)
            .await?;
        if result.rows_affected() == 0 {
            return Err(AppError::not_found(format!("no active token {token_id}")));
        }
        self.audit("cli", "revoke_token", "api_token", Some(token_id.to_string()), None)
            .await?;
        Ok(())
    }

    pub async fn list_tokens(&self) -> Result<Vec<Value>> {
        let rows = sqlx::query("SELECT token_id,actor,role,created_at,revoked_at FROM api_tokens ORDER BY token_id")
            .fetch_all(&self.pool)
            .await?;
        Ok(rows.iter().map(row_to_json).collect())
    }

    pub async fn authenticate(&self, token: &str) -> Result<Option<Principal>> {
        if token.is_empty() || token.len() > 256 {
            return Ok(None);
        }
        let row = sqlx::query("SELECT token_id,actor,role FROM api_tokens WHERE token_sha256=? AND revoked_at IS NULL")
            .bind(Self::digest(token))
            .fetch_optional(&self.pool)
            .await?;
        Ok(row.map(|r| Principal {
            actor: r.get("actor"),
            role: r.get("role"),
            token_id: r.get("token_id"),
        }))
    }

    pub async fn token_still_valid(&self, token_id: i64, role: &str) -> Result<bool> {
        let row = sqlx::query("SELECT role FROM api_tokens WHERE token_id=? AND revoked_at IS NULL")
            .bind(token_id)
            .fetch_optional(&self.pool)
            .await?;
        Ok(row.map(|r| r.get::<String, _>("role") == role).unwrap_or(false))
    }
}

pub fn row_to_json(row: &SqliteRow) -> Value {
    let mut map = serde_json::Map::new();
    for col in row.columns() {
        let name = col.name();
        let value = sqlite_value(row, name);
        map.insert(name.to_string(), value);
    }
    Value::Object(map)
}

fn sqlite_value(row: &SqliteRow, name: &str) -> Value {
    if let Ok(v) = row.try_get::<Option<i64>, _>(name) {
        return match v {
            Some(i) => json!(i),
            None => Value::Null,
        };
    }
    if let Ok(v) = row.try_get::<Option<f64>, _>(name) {
        return match v {
            Some(f) => json!(f),
            None => Value::Null,
        };
    }
    if let Ok(v) = row.try_get::<Option<String>, _>(name) {
        return match v {
            Some(s) => json!(s),
            None => Value::Null,
        };
    }
    Value::Null
}

fn sort_json(value: &Value) -> Value {
    match value {
        Value::Object(map) => {
            let mut keys: Vec<_> = map.keys().cloned().collect();
            keys.sort();
            let mut out = serde_json::Map::new();
            for k in keys {
                out.insert(k.clone(), sort_json(&map[&k]));
            }
            Value::Object(out)
        }
        Value::Array(items) => Value::Array(items.iter().map(sort_json).collect()),
        other => other.clone(),
    }
}

pub fn is_loopback(host: &str) -> bool {
    LOOPBACK_HOSTS.contains(&host)
}

pub fn require_bind_policy(
    host: &str,
    tls_cert: Option<&str>,
    tls_key: Option<&str>,
    behind_tls_proxy: bool,
) -> Result<()> {
    if tls_cert.is_some() != tls_key.is_some() {
        return Err(AppError::bad("--tls-cert and --tls-key must be given together"));
    }
    if !is_loopback(host) && tls_cert.is_none() && !behind_tls_proxy {
        return Err(AppError::bad(
            "binding beyond loopback requires --tls-cert/--tls-key or --behind-tls-proxy",
        ));
    }
    Ok(())
}
