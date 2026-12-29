#!/usr/bin/env python3
"""Prepare a local audio/stem folder into a LoRA-ready 48 kHz dataset and JSONL manifest.

Example:
    python src/tools/lora_dataset_prep.py \
        --input ~/Music/MyStems \
        --out ./datasets/my_rnb_lora \
        --style-dna dream-sextape-trilogy \
        --bpm 68 --bars 8
"""

from __future__ import annotations

import argparse
import hashlib
import json
from math import gcd
from pathlib import Path
import sys

import numpy as np
from scipy.signal import resample_poly
import soundfile as sf

# Allow running directly from a source checkout without installing globally.
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from acemusic.audio_output import RATE, write_audio
from acemusic.loop_cutter import bar_length_samples
from acemusic.style_dna import compose_prompt

AUDIO_EXTS = {".wav", ".flac", ".ogg", ".aiff", ".aif", ".mp3"}


def _to_stereo_48k(audio: np.ndarray, sr: int) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=1)
    elif arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    elif arr.shape[1] > 2:
        arr = arr[:, :2]
    if sr != RATE:
        g = gcd(int(sr), RATE)
        arr = resample_poly(arr, RATE // g, int(sr) // g, axis=0).astype(np.float32)
    return arr


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def prepare_dataset(
    input_dir: str | Path,
    out_dir: str | Path,
    *,
    style_dna: str | None = None,
    caption: str | None = None,
    bpm: float | None = None,
    bars: int | None = None,
    chunk_seconds: float = 30.0,
    min_rms_db: float = -45.0,
    mastering: str = "raw",
) -> dict:
    """Slice owned audio/stems into 48 kHz stereo WAVs + `dataset.jsonl` + `manifest.json`."""
    src_root = Path(input_dir).expanduser().resolve()
    dst_root = Path(out_dir).expanduser().resolve()
    clips_dir = dst_root / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    base_caption = caption or ""
    style_meta = None
    if style_dna:
        composed = compose_prompt(style_dna, user_notes=caption, bpm=bpm)
        base_caption = composed["caption"]
        style_meta = composed["style_dna"]
        if bpm is None:
            bpm = float(composed["bpm"])

    if bars and bpm and bpm > 0:
        chunk_samples = bar_length_samples(bpm, beats_per_bar=4, bars=bars, sample_rate=RATE)
    else:
        chunk_samples = max(RATE, int(round(chunk_seconds * RATE)))

    min_rms_linear = 10.0 ** (min_rms_db / 20.0)
    records: list[dict] = []
    source_files = sorted(
        p for p in src_root.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO_EXTS
    )

    for src in source_files:
        data, sr = sf.read(str(src), always_2d=True)
        audio = _to_stereo_48k(data, sr)
        sidecar_caption = src.with_suffix(".txt")
        file_caption = (
            sidecar_caption.read_text(encoding="utf-8").strip()
            if sidecar_caption.is_file()
            else base_caption
        )
        sidecar_lyrics = src.with_suffix(".lyrics.txt")
        file_lyrics = (
            sidecar_lyrics.read_text(encoding="utf-8").strip()
            if sidecar_lyrics.is_file()
            else ""
        )

        # Slice non-overlapping bar/time-aligned clips; include remainder if at least half a chunk.
        idx = 0
        for start in range(0, len(audio), chunk_samples):
            segment = audio[start : start + chunk_samples]
            if len(segment) < chunk_samples // 2:
                continue
            rms = float(np.sqrt(np.mean(segment * segment) + 1e-12))
            if rms < min_rms_linear:
                continue
            clip_name = f"{src.stem}_chunk{idx:03d}.wav"
            clip_path = clips_dir / clip_name
            write_audio(segment, clip_path, "wav", mastering=mastering)
            records.append(
                {
                    "id": f"{src.stem}_{idx:03d}",
                    "audio": f"clips/{clip_name}",
                    "source": src.name,
                    "sample_rate": RATE,
                    "channels": 2,
                    "duration_sec": round(len(segment) / RATE, 3),
                    "bpm": bpm,
                    "caption": file_caption,
                    "lyrics": file_lyrics,
                    "style_dna": style_meta,
                    "sha256": _sha256(clip_path),
                }
            )
            idx += 1

    jsonl_path = dst_root / "dataset.jsonl"
    jsonl_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + ("\n" if records else ""),
        encoding="utf-8",
    )
    manifest = {
        "format": "acemusic-lora-dataset",
        "version": 1,
        "input_dir": str(src_root),
        "out_dir": str(dst_root),
        "sample_rate": RATE,
        "mastering": mastering,
        "style_dna": style_meta,
        "bpm": bpm,
        "bars": bars,
        "clip_count": len(records),
        "total_seconds": round(sum(r["duration_sec"] for r in records), 2),
        "dataset_jsonl": "dataset.jsonl",
    }
    (dst_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare owned audio/stems into a 48 kHz LoRA dataset")
    parser.add_argument("--input", required=True, help="Folder of owned audio/stem files")
    parser.add_argument("--out", required=True, help="Destination dataset folder")
    parser.add_argument("--style-dna", help="Optional Style DNA preset ID for default captioning")
    parser.add_argument("--caption", help="Default caption (or extra notes when --style-dna is set)")
    parser.add_argument("--bpm", type=float, help="Known BPM for bar-aligned slicing")
    parser.add_argument("--bars", type=int, help="Bars per clip (requires --bpm or --style-dna)")
    parser.add_argument("--chunk-seconds", type=float, default=30.0, help="Clip length in seconds when --bars is omitted")
    parser.add_argument("--mastering", default="raw", choices=["raw", "default", "streaming"])
    args = parser.parse_args(argv)
    manifest = prepare_dataset(
        args.input,
        args.out,
        style_dna=args.style_dna,
        caption=args.caption,
        bpm=args.bpm,
        bars=args.bars,
        chunk_seconds=args.chunk_seconds,
        mastering=args.mastering,
    )
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
