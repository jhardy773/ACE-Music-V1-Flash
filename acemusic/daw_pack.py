"""One-click Logic Pro & Cook DAW Pack exporter.

Creates a structured `<BPM>bpm_<Key>_<Title>/` bundle containing raw + mastered mixes,
separated stems, optional 4/8/16-bar seamless loops, tempo-mapped MIDI + ABC score,
lyrics, and a machine-readable `manifest.json`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Iterable

import numpy as np

from .audio_output import RATE, profile_gain, write_audio
from .loop_cutter import cut_loops


def _sanitize_slug(text: str, fallback: str = "Untitled") -> str:
    cleaned = re.sub(r"[^\w\s-]", "", text or "", flags=re.UNICODE).strip()
    cleaned = re.sub(r"[\s-]+", "_", cleaned).strip("_")
    return cleaned[:64] or fallback


def _short_key(keyscale: str | None) -> str | None:
    if not keyscale:
        return None
    text = keyscale.strip().replace("♭", "b").replace("♯", "#")
    m = re.fullmatch(r"([A-Ga-g][#b]?)\s*(major|maj|minor|min|m)?", text, re.I)
    if not m:
        return _sanitize_slug(text, fallback="") or None
    tonic = m.group(1)[0].upper() + m.group(1)[1:]
    mode = (m.group(2) or "maj").lower()
    suffix = "min" if mode.startswith("m") and not mode.startswith("maj") else "maj"
    return f"{tonic}{suffix}"


def pack_folder_name(title: str | None, bpm: float | int | None = None, keyscale: str | None = None) -> str:
    parts: list[str] = []
    if bpm:
        try:
            bpm_val = float(bpm)
            if bpm_val > 0:
                parts.append(f"{int(round(bpm_val))}bpm")
        except (TypeError, ValueError):
            pass
    key_tag = _short_key(keyscale)
    if key_tag:
        parts.append(key_tag)
    parts.append(_sanitize_slug(title or "Untitled"))
    return "_".join(parts)


def _convert_abc_to_midi(abc_path: Path, midi_path: Path) -> bool:
    tool = os.environ.get("ACEMUSIC_ABC2MIDI") or shutil.which("abc2midi")
    if not tool:
        return False
    result = subprocess.run(
        [tool, str(abc_path), "-o", str(midi_path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result.returncode == 0 and midi_path.is_file()


def export_daw_pack(
    audio: np.ndarray,
    out_root: str | Path,
    *,
    title: str | None = None,
    song_id: str | None = None,
    bpm: float | None = None,
    keyscale: str | None = None,
    timesignature: str = "4/4",
    lyrics: str | None = None,
    abc: str | None = None,
    stems: dict[str, np.ndarray] | None = None,
    stem_model: str | None = None,
    master_profile: str = "streaming",
    include_float32: bool = False,
    loop_bars: Iterable[int] | None = (4, 8),
    tags: dict[str, Any] | None = None,
    extra_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Export a complete Logic Pro & Cook DAW Pack directory and return its manifest."""
    out_root = Path(out_root)
    folder = out_root / pack_folder_name(title, bpm=bpm, keyscale=keyscale)
    folder.mkdir(parents=True, exist_ok=True)
    slug = _sanitize_slug(title or "song")

    # 1. Mastered reference WAV (24-bit 48 kHz)
    master_name = f"01_master_{master_profile}.wav"
    master_path = folder / master_name
    write_audio(audio, master_path, "wav", mastering=master_profile, tags=tags)

    # 2. Raw unmastered WAV (-6 dBFS peak, no soft-clipper) for DAW mixing
    raw_gain = profile_gain(audio, "raw")
    raw_name = "02_raw_mix_-6dbfs_24bit.wav"
    raw_path = folder / raw_name
    write_audio(audio, raw_path, "wav", gain=raw_gain, mastering="raw", tags=tags)

    files: dict[str, str | None] = {
        "master": master_name,
        "raw_24bit": raw_name,
        "raw_32f": None,
    }
    if include_float32:
        raw32_name = "03_raw_mix_-6dbfs_32f.wav"
        write_audio(audio, folder / raw32_name, "wav", gain=raw_gain, mastering="raw32")
        files["raw_32f"] = raw32_name

    # 3. Separated stems (exported at the exact same raw headroom gain so they sum accurately)
    stem_files: dict[str, str] = {}
    if stems:
        stems_dir = folder / "stems"
        stems_dir.mkdir(exist_ok=True)
        for name, stem_audio in stems.items():
            safe_stem = _sanitize_slug(name, fallback="stem").lower()
            stem_rel = f"stems/{safe_stem}.wav"
            write_audio(stem_audio, folder / stem_rel, "wav", gain=raw_gain, mastering="raw")
            stem_files[safe_stem] = stem_rel

    # 4. Bar-grid seamless loops (optional, requires valid BPM)
    beats = 4
    try:
        beats = max(1, int(str(timesignature or "4").split("/")[0]))
    except (TypeError, ValueError):
        beats = 4
    loops_manifest: list[dict[str, Any]] = []
    if loop_bars and bpm and float(bpm) > 0:
        loops_dir = folder / "loops"
        loops_manifest = cut_loops(
            audio,
            float(bpm),
            loops_dir,
            bars_list=loop_bars,
            beats_per_bar=beats,
            stems=stems,
            mastering="raw",
        )
        for entry in loops_manifest:
            entry["full"] = f"loops/{entry['full']}"
            entry["stems"] = {k: f"loops/{v}" for k, v in entry["stems"].items()}

    # 5. ABC score & tempo-mapped MIDI
    midi_info: dict[str, str | None] = {"abc": None, "midi": None}
    if abc and abc.strip():
        midi_dir = folder / "midi"
        midi_dir.mkdir(exist_ok=True)
        abc_path = midi_dir / f"{slug}.abc"
        abc_path.write_text(abc.strip() + "\n", encoding="utf-8")
        midi_info["abc"] = f"midi/{abc_path.name}"
        midi_path = midi_dir / f"{slug}.mid"
        if _convert_abc_to_midi(abc_path, midi_path):
            midi_info["midi"] = f"midi/{midi_path.name}"

    # 6. Lyrics
    lyrics_rel = None
    if lyrics and lyrics.strip():
        (folder / "lyrics.txt").write_text(lyrics.strip() + "\n", encoding="utf-8")
        lyrics_rel = "lyrics.txt"

    manifest: dict[str, Any] = {
        "format": "acemusic-daw-pack",
        "version": 1,
        "daw_targets": ["Logic Pro", "Cook"],
        "folder": str(folder),
        "song_id": song_id,
        "title": title or "Untitled",
        "sample_rate": RATE,
        "channels": 2,
        "duration_sec": round(len(audio) / RATE, 3),
        "bpm": bpm,
        "key": keyscale,
        "timesignature": timesignature,
        "master_profile": master_profile,
        "stem_model": stem_model,
        "tagged": bool(tags),
        "files": files,
        "stems": stem_files,
        "loops": loops_manifest,
        "score": midi_info,
        "lyrics": lyrics_rel,
        "meta": extra_meta or {},
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return manifest
