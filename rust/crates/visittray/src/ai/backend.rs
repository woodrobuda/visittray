// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Pluggable OpenAI-compatible chat backend. Off unless the kill switch is on and URL+model are set.

use serde_json::{json, Value};

use super::killswitch::ai_enabled;
use crate::error::{AppError, Result};

pub struct BackendConfig {
    pub base_url: String,
    pub model: String,
    pub api_key: String,
}

impl BackendConfig {
    pub fn from_env() -> Result<Self> {
        if !ai_enabled() {
            return Err(AppError::bad("AI access is disabled"));
        }
        let base_url = std::env::var("REPO_AI_BASE_URL").unwrap_or_default();
        let model = std::env::var("REPO_AI_MODEL").unwrap_or_default();
        if base_url.is_empty() || model.is_empty() {
            return Err(AppError::bad("REPO_AI_BASE_URL and REPO_AI_MODEL must both be set"));
        }
        let parsed =
            url::Url::parse(&base_url).map_err(|_| AppError::bad("REPO_AI_BASE_URL must be an http(s) URL"))?;
        if parsed.scheme() != "http" && parsed.scheme() != "https" {
            return Err(AppError::bad("REPO_AI_BASE_URL must be an http(s) URL"));
        }
        if !parsed.username().is_empty() || parsed.password().is_some() {
            return Err(AppError::bad("REPO_AI_BASE_URL must not contain credentials"));
        }
        let host = parsed.host_str().unwrap_or("");
        let local = host == "127.0.0.1" || host == "localhost" || host == "::1";
        if !local {
            let allow = std::env::var("REPO_AI_ALLOW_REMOTE_BACKEND").unwrap_or_default();
            if !matches!(allow.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes" | "on") {
                return Err(AppError::bad(
                    "non-local model backends require REPO_AI_ALLOW_REMOTE_BACKEND=1",
                ));
            }
            if parsed.scheme() != "https" {
                return Err(AppError::bad("non-local model backends must use HTTPS"));
            }
        }
        let key_var = std::env::var("REPO_AI_API_KEY_ENV").unwrap_or_else(|_| "REPO_AI_API_KEY".into());
        Ok(Self {
            base_url: base_url.trim_end_matches('/').to_string(),
            model,
            api_key: std::env::var(key_var).unwrap_or_default(),
        })
    }
}

pub async fn complete(config: &BackendConfig, system: &str, user: &str) -> Result<String> {
    if !ai_enabled() {
        return Err(AppError::bad("AI access is disabled"));
    }
    let client = reqwest::Client::builder()
        .timeout(std::time::Duration::from_secs(60))
        .build()
        .map_err(|e| AppError::Internal(e.to_string()))?;
    let mut req = client
        .post(format!("{}/chat/completions", config.base_url))
        .json(&json!({
            "model": config.model,
            "temperature": 0.1,
            "max_tokens": 800,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user}
            ]
        }));
    if !config.api_key.is_empty() {
        req = req.bearer_auth(&config.api_key);
    }
    let response = req
        .send()
        .await
        .map_err(|_| AppError::bad("model backend unreachable"))?;
    if !response.status().is_success() {
        return Err(AppError::bad("model backend returned an error"));
    }
    let body: Value = response
        .json()
        .await
        .map_err(|_| AppError::bad("model backend returned invalid JSON"))?;
    Ok(body["choices"][0]["message"]["content"]
        .as_str()
        .unwrap_or("")
        .to_string())
}
