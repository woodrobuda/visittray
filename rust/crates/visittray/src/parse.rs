// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Strict input parsing matching `visittray.core`.

use serde_json::Value;

use crate::error::{AppError, BadRequest, Result};

pub const SENSITIVE_KEYS: &[&str] = &[
    "ssn",
    "password",
    "password_hash",
    "token",
    "secret",
    "api_key",
    "access_token",
    "refresh_token",
    "code",
    "enrollment_code",
];

/// Strict boolean parsing: never treat a non-empty string as true.
pub fn parse_bool(value: &Value, field: &str) -> Result<bool> {
    match value {
        Value::Bool(b) => Ok(*b),
        Value::Number(n) => {
            if n.as_i64() == Some(0) || n.as_u64() == Some(0) {
                Ok(false)
            } else if n.as_i64() == Some(1) || n.as_u64() == Some(1) {
                Ok(true)
            } else {
                Err(AppError::from(BadRequest(format!("{field} must be a boolean"))))
            }
        }
        Value::String(s) => match s.trim().to_ascii_lowercase().as_str() {
            "true" | "1" | "yes" | "on" => Ok(true),
            "false" | "0" | "no" | "off" => Ok(false),
            _ => Err(AppError::from(BadRequest(format!("{field} must be a boolean")))),
        },
        _ => Err(AppError::from(BadRequest(format!("{field} must be a boolean")))),
    }
}

pub fn parse_int(value: &Value, field: &str, minimum: Option<i64>, maximum: Option<i64>) -> Result<i64> {
    if value.is_boolean() || value.is_null() {
        return Err(AppError::from(BadRequest(format!("{field} must be an integer"))));
    }
    let number = match value {
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                i
            } else if let Some(f) = n.as_f64() {
                if f.fract() != 0.0 {
                    return Err(AppError::from(BadRequest(format!("{field} must be an integer"))));
                }
                f as i64
            } else {
                return Err(AppError::from(BadRequest(format!("{field} must be an integer"))));
            }
        }
        Value::String(s) => s
            .trim()
            .parse::<i64>()
            .map_err(|_| AppError::from(BadRequest(format!("{field} must be an integer"))))?,
        _ => return Err(AppError::from(BadRequest(format!("{field} must be an integer")))),
    };
    if let Some(min) = minimum {
        if number < min {
            return Err(AppError::from(BadRequest(format!("{field} must be >= {min}"))));
        }
    }
    if let Some(max) = maximum {
        if number > max {
            return Err(AppError::from(BadRequest(format!("{field} must be <= {max}"))));
        }
    }
    Ok(number)
}

pub fn parse_int_str(value: &str, field: &str, minimum: Option<i64>, maximum: Option<i64>) -> Result<i64> {
    parse_int(&Value::String(value.to_string()), field, minimum, maximum)
}

pub fn parse_text(value: Option<&Value>, field: &str, max_length: usize, required: bool) -> Result<String> {
    let value = match value {
        None | Some(Value::Null) => Value::String(String::new()),
        Some(v) => v.clone(),
    };
    if value.is_boolean() || value.is_object() || value.is_array() {
        return Err(AppError::from(BadRequest(format!("{field} must be text"))));
    }
    let text = match &value {
        Value::String(s) => s.trim().to_string(),
        Value::Number(n) => n.to_string().trim().to_string(),
        _ => return Err(AppError::from(BadRequest(format!("{field} must be text")))),
    };
    if required && text.is_empty() {
        return Err(AppError::from(BadRequest(format!("{field} is required"))));
    }
    if text.chars().count() > max_length {
        return Err(AppError::from(BadRequest(format!(
            "{field} exceeds {max_length} characters"
        ))));
    }
    if text
        .chars()
        .any(|ch| (ch as u32) < 32 && ch != '\t' && ch != '\n' && ch != '\r')
    {
        return Err(AppError::from(BadRequest(format!(
            "{field} contains control characters"
        ))));
    }
    Ok(text)
}

pub fn parse_text_str(value: &str, field: &str, max_length: usize, required: bool) -> Result<String> {
    parse_text(Some(&Value::String(value.to_string())), field, max_length, required)
}

/// Remove sensitive keys (recursively) before anything is written to the audit log.
pub fn scrub(details: &Value) -> Value {
    match details {
        Value::Object(map) => {
            let mut clean = serde_json::Map::new();
            for (key, value) in map {
                if SENSITIVE_KEYS.iter().any(|k| key.eq_ignore_ascii_case(k)) {
                    continue;
                }
                let next = if value.is_object() { scrub(value) } else { value.clone() };
                clean.insert(key.clone(), next);
            }
            Value::Object(clean)
        }
        other => other.clone(),
    }
}

pub fn json_object(value: &Value) -> Result<&serde_json::Map<String, Value>> {
    value
        .as_object()
        .ok_or_else(|| AppError::bad("body must be a JSON object"))
}
