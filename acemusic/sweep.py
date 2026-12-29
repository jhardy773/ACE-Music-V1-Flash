"""Batch seed / depth / LoRA sweep scorer and self-contained audition sheet generator."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

import numpy as np

from .audio_output import RATE


def _hf_ratio_db(mono: np.ndarray, sample_rate: int = RATE, split_hz: float = 4000.0) -> float:
    """Ratio (in dB) of energy above `split_hz` to total spectral energy."""
    if len(mono) < 1024:
        return 0.0
    n_fft = 4096
    hop = n_fft // 2
    window = np.hanning(n_fft).astype(np.float32)
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sample_rate)
    hf_mask = freqs >= split_hz
    total_e = 0.0
    hf_e = 0.0
    for start in range(0, len(mono) - n_fft + 1, hop):
        frame = mono[start : start + n_fft] * window
        power = np.abs(np.fft.rfft(frame)) ** 2
        total_e += float(np.sum(power))
        hf_e += float(np.sum(power[hf_mask]))
    if total_e <= 1e-12:
        return -60.0
    return float(10.0 * np.log10(max(hf_e, 1e-12) / total_e))


def score_audio_take(
    audio: np.ndarray,
    *,
    target_duration: float | None = None,
    sample_rate: int = RATE,
) -> dict[str, Any]:
    """Score a generated audio take on clipping, dynamics, late-song spectral drift, and duration."""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=1)
    n = len(arr)
    duration_sec = round(n / float(sample_rate), 3) if n else 0.0
    if n == 0:
        return {
            "duration_sec": 0.0,
            "peak_dbfs": -120.0,
            "rms_dbfs": -120.0,
            "crest_db": 0.0,
            "clipped_samples": 0,
            "spectral_drift_db": 0.0,
            "duration_error_sec": target_duration or 0.0,
            "composite_score": 0.0,
            "warnings": ["empty audio"],
        }

    abs_vals = np.abs(arr)
    peak = float(np.max(abs_vals))
    rms = float(np.sqrt(np.mean(arr * arr) + 1e-12))
    peak_dbfs = round(20.0 * np.log10(max(peak, 1e-6)), 2)
    rms_dbfs = round(20.0 * np.log10(max(rms, 1e-6)), 2)
    crest_db = round(peak_dbfs - rms_dbfs, 2)
    clipped_samples = int(np.sum(abs_vals >= 0.999))
    clip_ratio = clipped_samples / float(arr.size)

    # Compare high-frequency balance (>4 kHz) between early body and final quarter to spot long-horizon drift.
    mono = arr.mean(axis=1)
    q = max(1, n // 4)
    early_hf = _hf_ratio_db(mono[:q], sample_rate=sample_rate)
    late_hf = _hf_ratio_db(mono[-q:], sample_rate=sample_rate)
    spectral_drift_db = round(late_hf - early_hf, 2)

    score = 100.0
    warnings: list[str] = []

    if clip_ratio > 0.001:
        penalty = min(30.0, clip_ratio * 2000.0)
        score -= penalty
        warnings.append(f"clipping detected ({clipped_samples} samples)")
    if rms_dbfs < -36.0:
        score -= 25.0
        warnings.append("very quiet / near-silent output")
    if crest_db < 4.0:
        score -= 12.0
        warnings.append("over-compressed dynamics")
    elif crest_db > 22.0:
        score -= 6.0
        warnings.append("unusually sparse dynamics")
    if spectral_drift_db < -4.5:
        drift_pen = min(25.0, abs(spectral_drift_db + 4.5) * 4.0)
        score -= drift_pen
        warnings.append(f"late-song high-frequency rolloff ({spectral_drift_db:+.1f} dB)")

    duration_error = 0.0
    if target_duration is not None and target_duration > 0:
        duration_error = round(abs(duration_sec - float(target_duration)), 2)
        if duration_error > 8.0:
            score -= min(15.0, (duration_error - 8.0) * 0.5)
            warnings.append(f"duration off by {duration_error:.1f}s")

    return {
        "duration_sec": duration_sec,
        "peak_dbfs": peak_dbfs,
        "rms_dbfs": rms_dbfs,
        "crest_db": crest_db,
        "clipped_samples": clipped_samples,
        "spectral_drift_db": spectral_drift_db,
        "duration_error_sec": duration_error,
        "composite_score": round(max(0.0, min(100.0, score)), 2),
        "warnings": warnings,
    }


def write_audition_sheet(takes: list[dict[str, Any]], out_dir: str | Path, *, title: str = "ACE Music Seed Sweep") -> dict[str, Any]:
    """Rank takes by `composite_score` and write `audition.json` + self-contained `audition.html`."""
    dest = Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)
    ranked = sorted(
        takes,
        key=lambda t: float((t.get("metrics") or {}).get("composite_score", 0.0)),
        reverse=True,
    )
    summary = {
        "format": "acemusic-audition-sheet",
        "version": 1,
        "title": title,
        "count": len(ranked),
        "takes": ranked,
    }
    json_path = dest / "audition.json"
    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    rows = []
    for idx, take in enumerate(ranked, 1):
        m = take.get("metrics") or {}
        score = m.get("composite_score", 0.0)
        warns = ", ".join(m.get("warnings") or []) or "clean"
        audio_file = take.get("file") or ""
        song_id = take.get("id") or f"seed-{take.get('seed')}"
        export_cmd = f"acemusic export {song_id} --daw-pack --mastering streaming -o ./daw-packs"
        player = (
            f'<audio controls preload="none" src="{html.escape(Path(audio_file).name)}"></audio>'
            if audio_file
            else "<em>no file</em>"
        )
        rows.append(
            f"<tr>"
            f"<td><strong>#{idx}</strong></td>"
            f"<td><code>{html.escape(str(song_id))}</code><br><small>seed {html.escape(str(take.get('seed')))} · R={html.escape(str(take.get('loop_depth', 2)))}</small></td>"
            f"<td><span class='badge'>{score:.1f}</span></td>"
            f"<td>{m.get('duration_sec', 0)}s · RMS {m.get('rms_dbfs', 0)} dBFS · drift {m.get('spectral_drift_db', 0):+.1f} dB</td>"
            f"<td>{html.escape(warns)}</td>"
            f"<td>{player}<br><code class='cmd'>{html.escape(export_cmd)}</code></td>"
            f"</tr>"
        )

    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{html.escape(title)} — Audition Sheet</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #0f1116; color: #eceef2; margin: 24px; }}
  h1 {{ margin: 0 0 8px; font-size: 22px; }}
  p {{ color: #9aa3b2; margin: 0 0 18px; }}
  table {{ width: 100%; border-collapse: collapse; background: #161a22; border-radius: 10px; overflow: hidden; }}
  th, td {{ padding: 12px 14px; border-bottom: 1px solid #242a36; text-align: left; vertical-align: middle; font-size: 13px; }}
  th {{ background: #1c222d; color: #aeb7c7; font-weight: 600; }}
  .badge {{ display: inline-block; padding: 4px 9px; border-radius: 999px; background: #264d3b; color: #8af0be; font-weight: 700; }}
  code {{ background: #0c0e13; padding: 2px 6px; border-radius: 4px; font-size: 12px; }}
  .cmd {{ display: inline-block; margin-top: 6px; color: #9cc4ff; }}
  audio {{ width: 260px; height: 32px; }}
</style>
</head>
<body>
  <h1>{html.escape(title)}</h1>
  <p>{len(ranked)} takes ranked by clipping, dynamic range, late-song spectral stability, and duration accuracy.</p>
  <table>
    <thead><tr><th>Rank</th><th>Take</th><th>Score</th><th>Metrics</th><th>Notes</th><th>Audition &amp; Export</th></tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
</body>
</html>
"""
    html_path = dest / "audition.html"
    html_path.write_text(doc, encoding="utf-8")
    return {"json": str(json_path), "html": str(html_path), "ranked_count": len(ranked)}
