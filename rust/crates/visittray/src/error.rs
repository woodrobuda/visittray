// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Application errors mapped to HTTP status codes, matching the Python core.

use thiserror::Error;

/// Client supplied invalid input (HTTP 400).
#[derive(Debug, Error, Clone)]
#[error("{0}")]
pub struct BadRequest(pub String);

/// Requested object does not exist or is not visible (HTTP 404).
#[derive(Debug, Error, Clone)]
#[error("{0}")]
pub struct NotFound(pub String);

/// Caller's role does not allow the operation (HTTP 403).
#[derive(Debug, Error, Clone)]
#[error("{0}")]
pub struct Forbidden(pub String);

/// Request body exceeds the configured cap (HTTP 413).
#[derive(Debug, Error, Clone)]
#[error("request body too large")]
pub struct PayloadTooLarge;

/// Unified service error.
#[derive(Debug, Error)]
pub enum AppError {
    #[error("{0}")]
    BadRequest(#[from] BadRequest),
    #[error("{0}")]
    NotFound(#[from] NotFound),
    #[error("{0}")]
    Forbidden(#[from] Forbidden),
    #[error("{0}")]
    PayloadTooLarge(#[from] PayloadTooLarge),
    #[error("conflict with existing data")]
    Conflict,
    #[error("unauthorized")]
    Unauthorized,
    #[error("internal server error")]
    Internal(String),
}

impl AppError {
    pub fn bad(msg: impl Into<String>) -> Self {
        Self::BadRequest(BadRequest(msg.into()))
    }

    pub fn not_found(msg: impl Into<String>) -> Self {
        Self::NotFound(NotFound(msg.into()))
    }

    pub fn forbidden(msg: impl Into<String>) -> Self {
        Self::Forbidden(Forbidden(msg.into()))
    }

    pub fn status(&self) -> u16 {
        match self {
            Self::BadRequest(_) => 400,
            Self::Unauthorized => 401,
            Self::Forbidden(_) => 403,
            Self::NotFound(_) => 404,
            Self::Conflict => 409,
            Self::PayloadTooLarge(_) => 413,
            Self::Internal(_) => 500,
        }
    }

    pub fn client_message(&self) -> String {
        match self {
            Self::Internal(_) => "internal server error".into(),
            Self::Conflict => "conflict with existing data".into(),
            Self::Unauthorized => "unauthorized".into(),
            Self::PayloadTooLarge(_) => "request body too large".into(),
            other => other.to_string(),
        }
    }
}

impl From<sqlx::Error> for AppError {
    fn from(err: sqlx::Error) -> Self {
        if let sqlx::Error::Database(db) = &err {
            if db.is_unique_violation() || db.is_foreign_key_violation() || db.is_check_violation() {
                return Self::Conflict;
            }
        }
        tracing::error!(error = %err, "database error");
        Self::Internal(err.to_string())
    }
}

pub type Result<T> = std::result::Result<T, AppError>;
