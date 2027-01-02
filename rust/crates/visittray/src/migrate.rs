// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Numbered SQL migrations. The files are the same ones the Python service applies.

use sha2::{Digest, Sha256};
use sqlx::SqlitePool;

use crate::error::{AppError, Result};
use crate::timeutil::utc_now;

const MIGRATIONS: &[(&str, &str)] = &[
    (
        "0001_baseline.sql",
        include_str!("../../../../src/visittray/migrations/0001_baseline.sql"),
    ),
    (
        "0002_tokens_principals.sql",
        include_str!("../../../../src/visittray/migrations/0002_tokens_principals.sql"),
    ),
    (
        "0003_read_events.sql",
        include_str!("../../../../src/visittray/migrations/0003_read_events.sql"),
    ),
    (
        "0004_patient_channel.sql",
        include_str!("../../../../src/visittray/migrations/0004_patient_channel.sql"),
    ),
];

fn digest(sql: &str) -> String {
    hex::encode(Sha256::digest(sql.as_bytes()))
}

fn staff_expiry(now: &str) -> String {
    crate::timeutil::add_seconds(now, crate::store::staff_token_ttl_seconds())
}

pub async fn apply_migrations(pool: &SqlitePool) -> Result<()> {
    sqlx::query(
        "CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY, name TEXT NOT NULL, sha256 TEXT NOT NULL, applied_at TEXT NOT NULL)",
    )
    .execute(pool)
    .await?;
    let rows = sqlx::query("SELECT version, name, sha256 FROM schema_migrations")
        .fetch_all(pool)
        .await?;
    let mut applied = std::collections::HashMap::new();
    for row in rows {
        let version: i64 = sqlx::Row::get(&row, "version");
        let name: String = sqlx::Row::get(&row, "name");
        let sha: String = sqlx::Row::get(&row, "sha256");
        applied.insert(version, (name, sha));
    }
    let now = utc_now();
    for (name, sql) in MIGRATIONS {
        let version: i64 = name.split('_').next().unwrap_or("0").parse().unwrap_or(0);
        let sha = digest(sql);
        if let Some((prev_name, prev_sha)) = applied.get(&version) {
            if prev_sha != &sha || prev_name != name {
                return Err(AppError::Internal(format!("migration drift detected for {name}")));
            }
            continue;
        }
        if version == 2 {
            sqlx::query(
                "CREATE TABLE IF NOT EXISTS people (
                    person_id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL DEFAULT 'patient')",
            )
            .execute(pool)
            .await?;
        }
        if version == 4 {
            sqlx::query(
                "CREATE TABLE IF NOT EXISTS documents (
                    document_id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER, provider_id INTEGER,
                    created_at TEXT, document_type TEXT, summary TEXT, referring_provider TEXT, other_provider TEXT)",
            )
            .execute(pool)
            .await?;
        }
        sqlx::raw_sql(*sql).execute(pool).await?;
        if version == 2 {
            let expiry = staff_expiry(&now);
            sqlx::query("UPDATE api_tokens SET expires_at=? WHERE expires_at IS NULL AND revoked_at IS NULL")
                .bind(expiry)
                .execute(pool)
                .await?;
        }
        sqlx::query("INSERT INTO schema_migrations(version, name, sha256, applied_at) VALUES(?,?,?,?)")
            .bind(version)
            .bind(*name)
            .bind(sha)
            .bind(&now)
            .execute(pool)
            .await?;
    }
    Ok(())
}
