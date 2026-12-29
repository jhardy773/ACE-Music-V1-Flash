"""MLX LoRA preset registry binding LM and Flash DiT adapters to named Style DNA presets."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from . import lora as core_lora


def registry_path(override: str | Path | None = None) -> Path:
    if override is not None:
        return Path(override)
    env_path = os.environ.get("ACEMUSIC_LORA_PRESETS")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".config" / "acemusic" / "lora_presets.json"


def _validate_scale(scale: float, label: str) -> float:
    val = float(scale)
    if not 0.0 < val <= 2.0:
        raise ValueError(f"{label} must be in (0, 2], got {val}")
    return round(val, 4)


def load_registry(path: str | Path | None = None) -> dict[str, dict[str, Any]]:
    target = registry_path(path)
    if not target.is_file():
        return {}
    raw = json.loads(target.read_text(encoding="utf-8"))
    return raw.get("presets", {}) if isinstance(raw, dict) else {}


def _write_registry(presets: dict[str, dict[str, Any]], path: str | Path | None = None) -> Path:
    target = registry_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"version": 1, "presets": presets}, indent=2) + "\n", encoding="utf-8")
    tmp.replace(target)
    return target


def save_preset(
    name: str,
    *,
    lm_lora: str | Path | None = None,
    lm_scale: float = 1.0,
    dit_lora: str | Path | None = None,
    dit_scale: float = 1.0,
    style_dna: str | None = None,
    notes: str | None = None,
    validate_files: bool = True,
    path: str | Path | None = None,
) -> dict[str, Any]:
    """Register or update a named LM + Flash DiT LoRA preset."""
    key = name.strip()
    if not key:
        raise ValueError("LoRA preset name cannot be empty")
    if not lm_lora and not dit_lora:
        raise ValueError("Provide at least one of lm_lora or dit_lora")

    entry: dict[str, Any] = {
        "name": key,
        "style_dna": style_dna.strip() if style_dna else None,
        "notes": notes.strip() if notes else None,
        "lm": None,
        "dit": None,
    }
    if lm_lora:
        scale = _validate_scale(lm_scale, "lm_scale")
        resolved = core_lora.resolve(lm_lora) if validate_files else Path(lm_lora).expanduser()
        digest = core_lora.identity(resolved)[0] if validate_files else None
        entry["lm"] = {"path": str(resolved), "scale": scale, "sha256": digest}
    if dit_lora:
        scale = _validate_scale(dit_scale, "dit_scale")
        resolved = core_lora.resolve(dit_lora) if validate_files else Path(dit_lora).expanduser()
        digest = core_lora.identity(resolved)[0] if validate_files else None
        entry["dit"] = {"path": str(resolved), "scale": scale, "sha256": digest}

    presets = load_registry(path)
    presets[key] = entry
    _write_registry(presets, path)
    return entry


def get_preset(name: str, *, path: str | Path | None = None) -> dict[str, Any]:
    presets = load_registry(path)
    if name not in presets:
        raise KeyError(f"Unknown LoRA preset '{name}'")
    return presets[name]


def list_presets(*, style_dna: str | None = None, path: str | Path | None = None) -> list[dict[str, Any]]:
    items = list(load_registry(path).values())
    if style_dna:
        want = style_dna.strip().lower()
        items = [p for p in items if str(p.get("style_dna") or "").lower() == want]
    return items


def delete_preset(name: str, *, path: str | Path | None = None) -> bool:
    presets = load_registry(path)
    if name not in presets:
        return False
    del presets[name]
    _write_registry(presets, path)
    return True


def resolve_launch_flags(name: str, *, path: str | Path | None = None) -> list[str]:
    """Return `acemusic serve` / `service start` CLI flags for a saved LoRA preset."""
    preset = get_preset(name, path=path)
    flags: list[str] = []
    if preset.get("lm"):
        flags.extend(["--lora", preset["lm"]["path"], "--lora-scale", str(preset["lm"]["scale"])])
    if preset.get("dit"):
        flags.extend(["--dit-lora", preset["dit"]["path"], "--dit-lora-scale", str(preset["dit"]["scale"])])
    return flags
