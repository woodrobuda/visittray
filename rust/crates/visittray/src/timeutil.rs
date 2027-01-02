// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! UTC timestamps. `VISITTRAY_NOW` freezes time for deterministic parity dumps.

use time::format_description::well_known::Iso8601;
use time::macros::format_description;
use time::{Date, OffsetDateTime, PrimitiveDateTime};

use crate::error::{AppError, Result};

pub fn utc_now() -> String {
    if let Ok(fixed) = std::env::var("VISITTRAY_NOW") {
        if !fixed.is_empty() {
            return fixed;
        }
    }
    python_isoformat_aware(OffsetDateTime::now_utc())
}

/// Parse an ISO-8601 date-time the way Python `datetime.fromisoformat` does after replacing `Z`.
pub fn parse_datetime(value: &str, field: &str) -> Result<String> {
    let raw = value.replace('Z', "+00:00");
    if let Ok(dt) = OffsetDateTime::parse(&raw, &Iso8601::DEFAULT) {
        return Ok(python_isoformat_aware(dt));
    }
    let naive_fmts = [
        format_description!("[year]-[month]-[day]T[hour]:[minute]:[second]"),
        format_description!("[year]-[month]-[day] [hour]:[minute]:[second]"),
    ];
    for fmt in naive_fmts {
        if let Ok(naive) = PrimitiveDateTime::parse(&raw, fmt) {
            return Ok(naive
                .format(&format_description!("[year]-[month]-[day]T[hour]:[minute]:[second]"))
                .unwrap_or(raw.clone()));
        }
    }
    Err(AppError::bad(format!("{field} must be an ISO-8601 date-time")))
}

fn python_isoformat_aware(dt: OffsetDateTime) -> String {
    let offset = dt.offset();
    let sign = if offset.is_negative() { '-' } else { '+' };
    let hours = offset.whole_hours().unsigned_abs();
    let minutes = offset.minutes_past_hour().unsigned_abs();
    if dt.nanosecond() == 0 {
        format!(
            "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}{sign}{hours:02}:{minutes:02}",
            dt.year(),
            dt.month() as u8,
            dt.day(),
            dt.hour(),
            dt.minute(),
            dt.second()
        )
    } else {
        format!(
            "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}.{:06}{sign}{hours:02}:{minutes:02}",
            dt.year(),
            dt.month() as u8,
            dt.day(),
            dt.hour(),
            dt.minute(),
            dt.second(),
            dt.microsecond()
        )
    }
}

pub fn add_seconds(iso: &str, seconds: i64) -> String {
    let raw = iso.replace('Z', "+00:00");
    if let Ok(dt) = OffsetDateTime::parse(&raw, &Iso8601::DEFAULT) {
        return python_isoformat_aware(dt + time::Duration::seconds(seconds));
    }
    iso.to_string()
}

pub fn parse_date(value: &str) -> Result<String> {
    Date::parse(value, &format_description!("[year]-[month]-[day]"))
        .map(|d| format!("{:04}-{:02}-{:02}", d.year(), d.month() as u8, d.day()))
        .map_err(|_| AppError::bad("birth_date must be YYYY-MM-DD"))
}
