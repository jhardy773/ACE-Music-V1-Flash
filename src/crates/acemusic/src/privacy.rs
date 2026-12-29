//! Producer fork privacy, offline mode, and bearer-token authentication helpers.
//!
//! Offline mode defaults to `true` at runtime (unless disabled via `ACEMUSIC_OFFLINE=0`,
//! `--allow-online`, or `"offline": false` in `settings.json`). Explicit user-initiated
//! model downloads (`acemusic download`) remain available using official sources only.
use anyhow::{Result, bail};
use std::env;

pub const OFFLINE_ENV: &str = "ACEMUSIC_OFFLINE";
pub const API_TOKEN_ENV: &str = "ACEMUSIC_API_TOKEN";
pub const ALLOW_UNAUTH_REMOTE_ENV: &str = "ACEMUSIC_ALLOW_UNAUTHENTICATED_REMOTE";

fn parse_bool(value: &str) -> Option<bool> {
    match value.trim().to_ascii_lowercase().as_str() {
        "1" | "true" | "yes" | "on" => Some(true),
        "0" | "false" | "no" | "off" => Some(false),
        _ => None,
    }
}

/// Whether offline privacy mode is active.
///
/// In unit tests (`cfg!(test)`), defaults to `false` unless `ACEMUSIC_OFFLINE` is
/// explicitly set, keeping upstream test suites deterministic and isolated from local settings.
pub fn offline_mode() -> bool {
    if let Ok(raw) = env::var(OFFLINE_ENV)
        && let Some(parsed) = parse_bool(&raw)
    {
        return parsed;
    }
    if cfg!(test) {
        return false;
    }
    crate::settings::read()["offline"].as_bool().unwrap_or(true)
}

/// Whether automatic/background update checks are allowed.
pub fn allow_update_checks() -> bool {
    !offline_mode()
}

/// Whether online cloud music/video providers are allowed.
pub fn allow_online_providers() -> bool {
    !offline_mode()
}

/// Guard any online cloud provider request when offline mode is active.
pub fn require_online(feature: &str) -> Result<()> {
    if allow_online_providers() {
        return Ok(());
    }
    bail!(
        "{feature} is disabled in offline mode. Pass --allow-online or set {OFFLINE_ENV}=0 to enable."
    )
}

/// Configured API bearer token, if any.
///
/// Reads `ACEMUSIC_API_TOKEN` first, then `settings.json`'s `"api_token"` (outside tests).
pub fn api_token() -> Option<String> {
    if let Ok(token) = env::var(API_TOKEN_ENV) {
        let trimmed = token.trim();
        if !trimmed.is_empty() {
            return Some(trimmed.to_string());
        }
    }
    if cfg!(test) {
        return None;
    }
    crate::settings::read()["api_token"]
        .as_str()
        .map(str::trim)
        .filter(|value| !value.is_empty())
        .map(str::to_string)
}

/// Whether unauthenticated access on non-loopback hosts has been explicitly opted into.
pub fn allow_unauthenticated_remote() -> bool {
    env::var(ALLOW_UNAUTH_REMOTE_ENV)
        .ok()
        .and_then(|v| parse_bool(&v))
        .unwrap_or(false)
}

/// Constant-time byte slice equality for bearer token verification.
pub fn constant_time_eq(left: &[u8], right: &[u8]) -> bool {
    if left.len() != right.len() {
        return false;
    }
    let mut diff = 0u8;
    for (a, b) in left.iter().zip(right.iter()) {
        diff |= a ^ b;
    }
    diff == 0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn constant_time_equality_works() {
        assert!(constant_time_eq(b"secret-token-123", b"secret-token-123"));
        assert!(!constant_time_eq(b"secret-token-123", b"secret-token-124"));
        assert!(!constant_time_eq(b"short", b"longer-token"));
        assert!(constant_time_eq(b"", b""));
    }

    #[test]
    fn parse_bool_handles_truthy_and_falsy() {
        for truthy in ["1", "true", "TRUE", "yes", "on", " 1 "] {
            assert_eq!(parse_bool(truthy), Some(true), "{truthy}");
        }
        for falsy in ["0", "false", "FALSE", "no", "off", " 0 "] {
            assert_eq!(parse_bool(falsy), Some(false), "{falsy}");
        }
        assert_eq!(parse_bool("maybe"), None);
    }
}
