//! Curated Style DNA preset catalog and blender shared by the CLI, HTTP API, MCP server, and UI.
//!
//! Reads the bundled `acemusic/style_dna/catalog.json` and merges user overrides/additions
//! from `~/.config/acemusic/style_dna/*.json` (or `ACEMUSIC_STYLE_DNA_DIR`).
use anyhow::{Context, Result, bail};
use serde_json::{Value, json};
use std::{collections::BTreeMap, env, fs, path::PathBuf};

const BUILTIN_CATALOG: &str = include_str!("../../../../acemusic/style_dna/catalog.json");
const MAX_CAPTION_CHARS: usize = 950;

fn user_style_dir() -> PathBuf {
    if let Ok(dir) = env::var("ACEMUSIC_STYLE_DNA_DIR")
        && !dir.trim().is_empty()
    {
        return PathBuf::from(dir);
    }
    crate::address::config_dir().join("style_dna")
}

/// Load all built-in + user custom Style DNA presets, ordered by ID.
pub fn catalog() -> Vec<Value> {
    let parsed: Value =
        serde_json::from_str(BUILTIN_CATALOG).expect("bundled style_dna/catalog.json is valid");
    let mut order = Vec::new();
    let mut map: BTreeMap<String, Value> = BTreeMap::new();
    for preset in parsed["presets"].as_array().into_iter().flatten() {
        if let Some(id) = preset["id"].as_str() {
            let mut item = preset.clone();
            item["builtin"] = json!(true);
            order.push(id.to_string());
            map.insert(id.to_string(), item);
        }
    }
    let dir = user_style_dir();
    if dir.is_dir()
        && let Ok(entries) = fs::read_dir(&dir)
    {
        let mut files: Vec<PathBuf> = entries
            .filter_map(Result::ok)
            .map(|e| e.path())
            .filter(|p| p.extension().and_then(|e| e.to_str()) == Some("json"))
            .collect();
        files.sort();
        for file in files {
            let Ok(text) = fs::read_to_string(&file) else {
                continue;
            };
            let Ok(val) = serde_json::from_str::<Value>(&text) else {
                continue;
            };
            let items: Vec<Value> = if let Some(arr) = val["presets"].as_array() {
                arr.clone()
            } else if let Some(arr) = val.as_array() {
                arr.clone()
            } else if val.is_object() {
                vec![val]
            } else {
                Vec::new()
            };
            for entry in items {
                if let Some(id) = entry["id"].as_str() {
                    let mut merged = map.get(id).cloned().unwrap_or_else(|| json!({}));
                    if let (Some(dst), Some(src)) = (merged.as_object_mut(), entry.as_object()) {
                        for (k, v) in src {
                            dst.insert(k.clone(), v.clone());
                        }
                        dst.insert("builtin".into(), json!(false));
                    }
                    if !map.contains_key(id) {
                        order.push(id.to_string());
                    }
                    map.insert(id.to_string(), merged);
                }
            }
        }
    }
    order.into_iter().filter_map(|id| map.remove(&id)).collect()
}

pub fn list(family: Option<&str>, query: Option<&str>) -> Vec<Value> {
    let want_family = family.map(|s| s.trim().to_ascii_lowercase());
    let needle = query.map(|s| s.trim().to_ascii_lowercase());
    catalog()
        .into_iter()
        .filter(|p| {
            if let Some(ref fam) = want_family
                && !fam.is_empty()
                && p["family"].as_str().unwrap_or("").to_ascii_lowercase() != *fam
            {
                return false;
            }
            if let Some(ref q) = needle
                && !q.is_empty()
            {
                let hay = format!(
                    "{} {} {} {}",
                    p["id"].as_str().unwrap_or(""),
                    p["name"].as_str().unwrap_or(""),
                    p["era"].as_str().unwrap_or(""),
                    p["sonic_dna"].as_str().unwrap_or("")
                )
                .to_ascii_lowercase();
                if !hay.contains(q) {
                    return false;
                }
            }
            true
        })
        .collect()
}

pub fn get(id: &str) -> Result<Value> {
    let want = id.trim().to_ascii_lowercase();
    let all = catalog();
    all.iter()
        .find(|p| p["id"].as_str().unwrap_or("").eq_ignore_ascii_case(&want))
        .cloned()
        .with_context(|| {
            let names: Vec<_> = all
                .iter()
                .filter_map(|p| p["id"].as_str())
                .collect();
            format!(
                "Unknown Style DNA preset '{id}'. Available: {}",
                names.join(", ")
            )
        })
}

pub fn parse_blends(specs: &[String]) -> Result<Vec<(String, f64)>> {
    let mut out = Vec::new();
    for raw in specs {
        let trimmed = raw.trim();
        if trimmed.is_empty() {
            continue;
        }
        let (id, weight) = if let Some((left, right)) = trimmed.rsplit_once(':') {
            let w: f64 = right
                .trim()
                .parse()
                .with_context(|| format!("Invalid blend weight in '{trimmed}'"))?;
            (left.trim().to_string(), w)
        } else {
            (trimmed.to_string(), 0.35)
        };
        if !(weight > 0.0 && weight <= 1.0) {
            bail!("Blend weight for '{id}' must be in (0, 1], got {weight}");
        }
        out.push((id, weight));
    }
    Ok(out)
}

fn trim_caption(text: &str, limit: usize) -> String {
    let clean = text.split_whitespace().collect::<Vec<_>>().join(" ");
    if clean.len() <= limit {
        return clean;
    }
    let mut end = limit.saturating_sub(1).min(clean.len());
    while end > 0 && !clean.is_char_boundary(end) {
        end -= 1;
    }
    let slice = &clean[..end];
    let cut = slice
        .rsplit_once(',')
        .map(|(a, _)| a)
        .unwrap_or(slice)
        .rsplit_once(' ')
        .map(|(a, _)| a)
        .unwrap_or(slice)
        .trim_end_matches([' ', ',', '.', ';']);
    format!("{cut}.")
}

#[allow(clippy::too_many_arguments)]
pub fn compose(
    primary_id: &str,
    blends: &[(String, f64)],
    user_notes: Option<&str>,
    bpm: Option<f64>,
    keyscale: Option<&str>,
    instrumental: bool,
    include_abc: bool,
    raw_caption: bool,
) -> Result<Value> {
    let primary = get(primary_id)?;
    let mut secondaries = Vec::new();
    for (sid, weight) in blends {
        secondaries.push((get(sid)?, *weight));
    }

    let resolved_bpm = if let Some(b) = bpm {
        b.round() as i64
    } else {
        let mut total_w = 1.0;
        let mut weighted = primary["default_bpm"].as_f64().unwrap_or(80.0);
        for (sec, w) in &secondaries {
            weighted += sec["default_bpm"].as_f64().unwrap_or(80.0) * w;
            total_w += w;
        }
        (weighted / total_w).round() as i64
    };
    let resolved_key = keyscale
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .or_else(|| primary["default_key"].as_str())
        .map(str::to_string);
    let timesignature = primary["timesignature"]
        .as_str()
        .unwrap_or("4/4")
        .to_string();

    let mut parts: Vec<String> = Vec::new();
    if let Some(sonic) = primary["sonic_dna"].as_str() {
        parts.push(sonic.trim().to_string());
    }
    for (sec, weight) in &secondaries {
        let intensity = if *weight >= 0.5 {
            "strongly blended with"
        } else {
            "infused with subtle accents of"
        };
        if let Some(sonic) = sec["sonic_dna"].as_str() {
            let snippet = sonic
                .split(',')
                .map(str::trim)
                .filter(|c| !c.is_empty())
                .take(4)
                .collect::<Vec<_>>()
                .join(", ");
            parts.push(format!("{intensity} {snippet}"));
        }
    }
    if instrumental {
        parts.push("purely instrumental arrangement, no lead or background vocals".into());
    } else {
        if let Some(vocal) = primary["vocal_dna"].as_str()
            && !vocal.trim().is_empty()
        {
            parts.push(vocal.trim().to_string());
        }
        for (sec, weight) in &secondaries {
            if *weight >= 0.45
                && let Some(vocal) = sec["vocal_dna"].as_str()
            {
                let snippet = vocal
                    .split(',')
                    .map(str::trim)
                    .filter(|c| !c.is_empty())
                    .take(2)
                    .collect::<Vec<_>>()
                    .join(", ");
                if !snippet.is_empty() {
                    parts.push(format!("vocal touch of {snippet}"));
                }
            }
        }
    }
    if let Some(arr) = primary["arrangement_dna"].as_str()
        && !arr.trim().is_empty()
    {
        parts.push(arr.trim().to_string());
    }

    let tempo_key = match &resolved_key {
        Some(k) => format!("{resolved_bpm} BPM, {k}"),
        None => format!("{resolved_bpm} BPM"),
    };
    let mut tail_parts = Vec::new();
    if let Some(notes) = user_notes.map(str::trim).filter(|s| !s.is_empty()) {
        tail_parts.push(notes.trim_end_matches('.').to_string());
    }
    tail_parts.push(tempo_key);
    let tail = tail_parts.join(". ");
    let body = parts
        .iter()
        .map(|p| p.trim_end_matches('.'))
        .collect::<Vec<_>>()
        .join(". ");
    let body_budget = MAX_CAPTION_CHARS.saturating_sub(tail.len() + 2).max(120);
    let caption = format!("{} {}.", trim_caption(&body, body_budget), tail);

    let abc_template = if include_abc {
        primary["abc_template"].as_str().map(str::to_string)
    } else {
        None
    };

    Ok(json!({
        "style_dna": {
            "primary": primary["id"],
            "blends": secondaries.iter().map(|(s, w)| json!({"id": s["id"], "weight": w})).collect::<Vec<_>>(),
        },
        "caption": caption,
        "raw_caption": raw_caption,
        "plan_caption": if raw_caption { Value::String(caption.clone()) } else { Value::Null },
        "plan_caption_prompt": raw_caption,
        "bpm": resolved_bpm,
        "keyscale": resolved_key,
        "timesignature": timesignature,
        "loop_depth": primary["loop_depth"].as_u64().unwrap_or(2),
        "section_tags": primary["section_tags"],
        "abc_template": abc_template,
        "lora_preset": primary["lora_preset"],
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bundled_catalog_has_all_twenty_presets_and_blends_cleanly() {
        let all = catalog();
        assert_eq!(all.len(), 20);
        assert!(get("dream-sextape-trilogy").is_ok());
        assert!(get("dream-sextape-4").is_ok());
        assert!(get("stevie-classic-funk").is_ok());
        let blends = parse_blends(&["stevie-rhodes-ballad:0.35".into()]).unwrap();
        let composed = compose(
            "dream-sextape-trilogy",
            &blends,
            Some("warm analog guitar swells"),
            None,
            None,
            false,
            true,
            true,
        )
        .unwrap();
        let caption = composed["caption"].as_str().unwrap();
        assert!(caption.len() <= MAX_CAPTION_CHARS + 2);
        assert!(caption.contains("warm analog guitar swells"));
        assert!(composed["abc_template"].as_str().unwrap().contains("X:1"));
    }
}
