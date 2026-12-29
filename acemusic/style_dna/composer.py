"""Blendable Style DNA prompt, ABC harmonic template, and LoRA composer.

Loads built-in presets from `catalog.json` and merges user overrides/additions from
`~/.config/acemusic/style_dna/*.json` (or `ACEMUSIC_STYLE_DNA_DIR`).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

BUILTIN_CATALOG = Path(__file__).with_name("catalog.json")
# Keep composed descriptions comfortably within the DiT 512-token text conditioning window.
MAX_CAPTION_CHARS = 950


def user_style_dir() -> Path:
    override = os.environ.get("ACEMUSIC_STYLE_DNA_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / "acemusic" / "style_dna"


def load_catalog(extra_dir: str | Path | None = None) -> dict[str, dict[str, Any]]:
    """Return all built-in + user Style DNA presets keyed by preset ID."""
    raw = json.loads(BUILTIN_CATALOG.read_text(encoding="utf-8"))
    catalog: dict[str, dict[str, Any]] = {}
    for preset in raw.get("presets", []):
        item = dict(preset)
        item["builtin"] = True
        catalog[item["id"]] = item

    custom_root = Path(extra_dir) if extra_dir is not None else user_style_dir()
    if custom_root.is_dir():
        for file in sorted(custom_root.glob("*.json")):
            try:
                loaded = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            entries = loaded.get("presets", [loaded]) if isinstance(loaded, dict) else loaded
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if isinstance(entry, dict) and entry.get("id"):
                    merged = dict(catalog.get(entry["id"], {}), **entry)
                    merged["builtin"] = False
                    catalog[merged["id"]] = merged
    return catalog


def list_presets(
    *,
    family: str | None = None,
    query: str | None = None,
    extra_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """List Style DNA presets with optional family or substring filtering."""
    items = list(load_catalog(extra_dir=extra_dir).values())
    if family:
        want = family.strip().lower()
        items = [p for p in items if str(p.get("family", "")).lower() == want]
    if query:
        needle = query.strip().lower()
        items = [
            p
            for p in items
            if needle in p["id"].lower()
            or needle in str(p.get("name", "")).lower()
            or needle in str(p.get("era", "")).lower()
            or needle in str(p.get("sonic_dna", "")).lower()
        ]
    return items


def get_preset(preset_id: str, *, extra_dir: str | Path | None = None) -> dict[str, Any]:
    catalog = load_catalog(extra_dir=extra_dir)
    key = preset_id.strip().lower()
    if key in catalog:
        return catalog[key]
    available = ", ".join(sorted(catalog))
    raise KeyError(f"Unknown Style DNA preset '{preset_id}'. Available: {available}")


def parse_blend_specs(specs: list[str] | None) -> list[tuple[str, float]]:
    """Parse `--blend preset_id:0.35` items into `(preset_id, weight)` pairs."""
    parsed: list[tuple[str, float]] = []
    for raw in specs or []:
        text = raw.strip()
        if not text:
            continue
        if ":" in text:
            pid, weight_raw = text.rsplit(":", 1)
            weight = float(weight_raw)
        else:
            pid, weight = text, 0.35
        if not 0.0 < weight <= 1.0:
            raise ValueError(f"Blend weight for '{pid}' must be in (0, 1], got {weight}")
        parsed.append((pid.strip(), weight))
    return parsed


def _trim_caption(text: str, limit: int = MAX_CAPTION_CHARS) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    trimmed = clean[: limit - 1].rsplit(",", 1)[0].rsplit(" ", 1)[0].rstrip(" ,.;")
    return trimmed + "."


def compose_prompt(
    primary_id: str,
    *,
    blends: list[tuple[str, float]] | None = None,
    user_notes: str | None = None,
    bpm: float | None = None,
    keyscale: str | None = None,
    instrumental: bool = False,
    include_abc: bool = False,
    raw_caption: bool = True,
    extra_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Compose a DiT-optimized generation payload from primary + secondary Style DNA presets."""
    primary = get_preset(primary_id, extra_dir=extra_dir)
    secondary_items: list[tuple[dict[str, Any], float]] = []
    for sid, weight in blends or []:
        secondary_items.append((get_preset(sid, extra_dir=extra_dir), float(weight)))

    # Compute weighted BPM if user did not specify one explicitly.
    if bpm is not None:
        resolved_bpm = float(bpm)
    else:
        total_w = 1.0
        weighted_bpm = float(primary.get("default_bpm", 80))
        for sec, weight in secondary_items:
            weighted_bpm += float(sec.get("default_bpm", 80)) * weight
            total_w += weight
        resolved_bpm = round(weighted_bpm / total_w)

    resolved_key = (keyscale or primary.get("default_key") or "").strip() or None
    timesignature = str(primary.get("timesignature") or "4/4")

    parts: list[str] = [primary["sonic_dna"].strip()]
    for sec, weight in secondary_items:
        intensity = "strongly blended with" if weight >= 0.5 else "infused with subtle accents of"
        # Take the core instrumentation clause from the secondary preset to stay concise.
        sec_clauses = [c.strip() for c in sec["sonic_dna"].split(",") if c.strip()]
        snippet = ", ".join(sec_clauses[:4])
        parts.append(f"{intensity} {snippet}")

    if instrumental:
        parts.append("purely instrumental arrangement, no lead or background vocals")
    else:
        vocal = primary.get("vocal_dna", "").strip()
        if vocal:
            parts.append(vocal)
        for sec, weight in secondary_items:
            if weight >= 0.45 and sec.get("vocal_dna"):
                v_clauses = [c.strip() for c in sec["vocal_dna"].split(",") if c.strip()]
                parts.append(f"vocal touch of {', '.join(v_clauses[:2])}")

    if primary.get("arrangement_dna"):
        parts.append(primary["arrangement_dna"].strip())

    tempo_key = f"{int(round(resolved_bpm))} BPM"
    if resolved_key:
        tempo_key += f", {resolved_key}"

    # Always preserve explicit user_notes and tempo/key inside the DiT text budget.
    tail_parts = [p.strip().rstrip(".") for p in (user_notes, tempo_key) if p and p.strip()]
    tail = ". ".join(tail_parts)
    body = ". ".join(p.rstrip(".") for p in parts if p)
    if tail:
        body_budget = max(120, MAX_CAPTION_CHARS - len(tail) - 2)
        caption = f"{_trim_caption(body, limit=body_budget)} {tail}."
    else:
        caption = _trim_caption(body, limit=MAX_CAPTION_CHARS)

    abc_score = None
    if include_abc and primary.get("abc_template"):
        abc_score = primary["abc_template"]

    payload: dict[str, Any] = {
        "style_dna": {
            "primary": primary["id"],
            "blends": [{"id": s["id"], "weight": w} for s, w in secondary_items],
        },
        "caption": caption,
        "raw_caption": bool(raw_caption),
        "plan_caption": caption if raw_caption else None,
        "plan_caption_prompt": bool(raw_caption),
        "bpm": int(round(resolved_bpm)),
        "keyscale": resolved_key,
        "timesignature": timesignature,
        "loop_depth": int(primary.get("loop_depth", 2)),
        "section_tags": list(primary.get("section_tags") or []),
        "abc_template": abc_score,
        "lora_preset": primary.get("lora_preset"),
    }
    return payload
