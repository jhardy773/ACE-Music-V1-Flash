//! Post-export hooks and watch-folder sync for Logic Pro and Cook DAW workflows.
//!
//! Configured in `settings.json`:
//! - `"watch_folder": "~/Music/ACE-Inbox"` — copies exported DAW packs automatically.
//! - `"post_export_hook": "/path/to/script.sh"` — runs a local shell script with
//!   `ACEMUSIC_PACK_DIR` and `ACEMUSIC_MANIFEST` set.
use anyhow::{Context, Result, bail};
use serde_json::{Value, json};
use std::{
    fs,
    path::{Path, PathBuf},
    process::Command,
};

fn expand_home(raw: &str) -> PathBuf {
    let home = std::env::var_os("HOME")
        .or_else(|| std::env::var_os("USERPROFILE"))
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    if raw == "~" {
        home
    } else if let Some(rest) = raw.strip_prefix("~/") {
        home.join(rest)
    } else {
        PathBuf::from(raw)
    }
}

fn copy_dir_recursive(src: &Path, dst: &Path) -> Result<()> {
    fs::create_dir_all(dst).with_context(|| format!("Cannot create {}", dst.display()))?;
    for entry in fs::read_dir(src).with_context(|| format!("Cannot read {}", src.display()))? {
        let entry = entry?;
        let target = dst.join(entry.file_name());
        let kind = entry.file_type()?;
        if kind.is_dir() {
            copy_dir_recursive(&entry.path(), &target)?;
        } else if kind.is_file() {
            fs::copy(entry.path(), &target).with_context(|| {
                format!(
                    "Cannot copy {} to {}",
                    entry.path().display(),
                    target.display()
                )
            })?;
        }
    }
    Ok(())
}

/// Sync an exported DAW pack to `watch_folder` and/or execute a local `post_export_hook`.
pub fn after_daw_pack(pack_dir: &Path, settings: &Value) -> Result<Value> {
    let mut report = json!({
        "synced_to": null,
        "hook_ran": false,
        "hook_status": null,
    });

    if let Some(raw_watch) = settings["watch_folder"]
        .as_str()
        .map(str::trim)
        .filter(|s| !s.is_empty())
    {
        let watch_root = expand_home(raw_watch);
        let folder_name = pack_dir
            .file_name()
            .context("Exported DAW pack has no folder name")?;
        let target = watch_root.join(folder_name);
        if target != pack_dir {
            copy_dir_recursive(pack_dir, &target)?;
            report["synced_to"] = json!(target.to_string_lossy());
        }
    }

    if let Some(raw_hook) = settings["post_export_hook"]
        .as_str()
        .map(str::trim)
        .filter(|s| !s.is_empty())
    {
        let lower = raw_hook.to_ascii_lowercase();
        if lower.starts_with("http://") || lower.starts_with("https://") {
            crate::privacy::require_online("Post-export HTTP webhook")?;
            let manifest = fs::read(pack_dir.join("manifest.json")).unwrap_or_default();
            let agent: ureq::Agent = ureq::Agent::config_builder()
                .timeout_global(Some(std::time::Duration::from_secs(10)))
                .http_status_as_error(false)
                .build()
                .into();
            let resp = agent
                .post(raw_hook)
                .header("Content-Type", "application/json")
                .send(manifest.as_slice())
                .with_context(|| format!("Post-export webhook failed: {raw_hook}"))?;
            report["hook_ran"] = json!(true);
            report["hook_status"] = json!(resp.status().as_u16());
        } else {
            let script = expand_home(raw_hook);
            if !script.is_file() {
                bail!("post_export_hook not found: {}", script.display());
            }
            let manifest_path = pack_dir.join("manifest.json");
            let status = Command::new(&script)
                .env("ACEMUSIC_PACK_DIR", pack_dir)
                .env("ACEMUSIC_MANIFEST", &manifest_path)
                .status()
                .with_context(|| format!("Failed to run post_export_hook {}", script.display()))?;
            report["hook_ran"] = json!(true);
            report["hook_status"] = json!(status.code().unwrap_or(-1));
        }
    }

    Ok(report)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn watch_folder_copies_daw_pack_cleanly() {
        let base = std::env::temp_dir().join(format!("acemusic-hooks-{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let src = base.join("out").join("74bpm_F#min_Midnight_Silk");
        let watch = base.join("inbox");
        fs::create_dir_all(src.join("stems")).unwrap();
        fs::write(src.join("manifest.json"), r#"{"bpm":74}"#).unwrap();
        fs::write(src.join("stems").join("vocals.wav"), b"RIFF").unwrap();

        let report = after_daw_pack(&src, &json!({"watch_folder": watch.to_string_lossy()})).unwrap();
        let synced = PathBuf::from(report["synced_to"].as_str().unwrap());
        assert!(synced.join("manifest.json").is_file());
        assert!(synced.join("stems").join("vocals.wav").is_file());
        assert_eq!(report["hook_ran"], false);
        fs::remove_dir_all(&base).unwrap();
    }

    #[test]
    fn offline_mode_blocks_http_webhook() {
        let base = std::env::temp_dir().join(format!("acemusic-hooks-off-{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        fs::create_dir_all(&base).unwrap();
        unsafe { std::env::set_var(crate::privacy::OFFLINE_ENV, "1") };
        let err = after_daw_pack(&base, &json!({"post_export_hook": "https://example.com/hook"}))
            .unwrap_err();
        unsafe { std::env::remove_var(crate::privacy::OFFLINE_ENV) };
        assert!(err.to_string().contains("offline mode"));
        let _ = fs::remove_dir_all(&base);
    }
}
