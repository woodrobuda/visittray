// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Master kill switch: AI is off unless REPO_AI_ENABLED is explicitly on.

use std::collections::HashMap;

pub const ENABLE_VAR: &str = "REPO_AI_ENABLED";
pub const DISABLE_VAR: &str = "REPO_AI_DISABLED";
pub const EXIT_DISABLED: i32 = 3;
pub const DISABLED_MESSAGE: &str = "AI access is disabled. Set REPO_AI_ENABLED=1 (and leave REPO_AI_DISABLED unset) to enable it; REPO_AI_DISABLED=1 always keeps it off. Nothing was started and no model was contacted.";

const TRUE: [&str; 4] = ["1", "true", "yes", "on"];
const FALSE: [&str; 5] = ["", "0", "false", "no", "off"];

pub fn ai_enabled() -> bool {
    ai_enabled_from(&std::env::vars().collect())
}

pub fn ai_enabled_from(env: &HashMap<String, String>) -> bool {
    let disabled = env
        .get(DISABLE_VAR)
        .map(|s| s.trim().to_ascii_lowercase())
        .unwrap_or_default();
    if !FALSE.contains(&disabled.as_str()) {
        return false;
    }
    let enabled = env
        .get(ENABLE_VAR)
        .map(|s| s.trim().to_ascii_lowercase())
        .unwrap_or_default();
    TRUE.contains(&enabled.as_str())
}
