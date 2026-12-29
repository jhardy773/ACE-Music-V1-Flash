"""BPM and bar-grid loop cutter for Logic Pro and Cook DAW sampling workflows."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import numpy as np

from .audio_output import RATE, write_audio


def bar_length_samples(bpm: float, beats_per_bar: int = 4, bars: int = 4, sample_rate: int = RATE) -> int:
    """Exact sample count for `bars` bars at `bpm` and `beats_per_bar`."""
    if bpm <= 0:
        raise ValueError("BPM must be positive")
    if beats_per_bar <= 0 or bars <= 0:
        raise ValueError("beats_per_bar and bars must be positive")
    seconds = bars * beats_per_bar * (60.0 / float(bpm))
    return max(1, int(round(seconds * sample_rate)))


def estimate_downbeat_offset(
    audio: np.ndarray,
    bpm: float,
    beats_per_bar: int = 4,
    sample_rate: int = RATE,
) -> int:
    """Estimate sample offset of beat 1 within the first bar using onset-energy phase correlation."""
    n = len(audio)
    if n == 0 or bpm <= 0:
        return 0
    hop = max(1, sample_rate // 100)  # 10 ms frame resolution
    mono = audio.mean(axis=1) if audio.ndim == 2 else audio
    usable = (len(mono) // hop) * hop
    if usable < hop * 4:
        return 0
    frames = mono[:usable].reshape(-1, hop)
    energy = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    onset = np.maximum(0.0, np.diff(energy, prepend=energy[0]))

    beat_frames = (60.0 / float(bpm)) * (sample_rate / hop)
    bar_frames = max(1, int(round(beat_frames * beats_per_bar)))
    if len(onset) <= bar_frames:
        return 0

    # Score candidate phase offsets across the first bar by summing onset energy at every beat grid point.
    max_phase = min(bar_frames, len(onset) // 2)
    best_phase = 0
    best_score = -1.0
    num_beats = int((len(onset) - max_phase) / beat_frames)
    if num_beats < 2:
        return 0
    beat_offsets = np.round(np.arange(num_beats) * beat_frames).astype(int)
    # Give extra weight to downbeats (every `beats_per_bar` beats).
    weights = np.where(np.arange(num_beats) % beats_per_bar == 0, 1.5, 1.0)
    for phase in range(max_phase):
        idx = phase + beat_offsets
        idx = idx[idx < len(onset)]
        score = float(np.dot(onset[idx], weights[: len(idx)]))
        if score > best_score:
            best_score = score
            best_phase = phase
    return int(best_phase * hop)


def find_best_window(
    audio: np.ndarray,
    length_samples: int,
    downbeat_offset: int,
    one_bar_samples: int,
    start_bar: int | None = None,
) -> int:
    """Return a bar-aligned start sample for a loop of `length_samples`."""
    total = len(audio)
    if total <= length_samples:
        return 0
    if start_bar is not None:
        pos = downbeat_offset + max(0, int(start_bar)) * one_bar_samples
        return min(pos, total - length_samples)

    # Prefer the musical body (15%–85%) to avoid intro fade-ins or outro silence.
    min_start = max(downbeat_offset, int(total * 0.15))
    max_start = min(total - length_samples, int(total * 0.85) - length_samples)
    if max_start < min_start:
        min_start = downbeat_offset
        max_start = total - length_samples

    first_bar = max(0, int(np.ceil((min_start - downbeat_offset) / max(1, one_bar_samples))))
    last_bar = max(first_bar, int(np.floor((max_start - downbeat_offset) / max(1, one_bar_samples))))

    best_pos = min(downbeat_offset + first_bar * one_bar_samples, total - length_samples)
    best_rms = -1.0
    for bar_idx in range(first_bar, last_bar + 1):
        pos = downbeat_offset + bar_idx * one_bar_samples
        if pos + length_samples > total:
            break
        window = audio[pos : pos + length_samples]
        rms = float(np.sqrt(np.mean(window * window) + 1e-12))
        if rms > best_rms:
            best_rms = rms
            best_pos = pos
    return int(best_pos)


def make_seamless_loop(segment: np.ndarray, fade_ms: float = 4.0, sample_rate: int = RATE) -> np.ndarray:
    """Apply a short equal-power boundary micro-crossfade while preserving exact bar length."""
    out = np.array(segment, dtype=np.float32, copy=True)
    fade = min(int(round((fade_ms / 1000.0) * sample_rate)), len(out) // 8)
    if fade <= 1:
        return out
    t = np.linspace(0.0, np.pi * 0.5, fade, dtype=np.float32)[:, None]
    fade_in = np.sin(t)
    fade_out = np.cos(t)
    # Blend the tail smoothly into the head and gently taper the exact seam to avoid clicks.
    head = out[:fade].copy()
    tail = out[-fade:].copy()
    out[:fade] = head * fade_in + tail * (1.0 - fade_in) * 0.35
    out[-fade:] = tail * fade_out + head * (1.0 - fade_out) * 0.35
    return np.clip(out, -1.0, 1.0)


def cut_loops(
    audio: np.ndarray,
    bpm: float,
    out_dir: str | Path,
    *,
    bars_list: Iterable[int] = (4, 8),
    beats_per_bar: int = 4,
    start_bar: int | None = None,
    stems: dict[str, np.ndarray] | None = None,
    mastering: str = "raw",
    sample_rate: int = RATE,
) -> list[dict]:
    """Slice bar-snapped seamless loops from full mix and optional synchronized stems."""
    dest = Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)
    one_bar = bar_length_samples(bpm, beats_per_bar=beats_per_bar, bars=1, sample_rate=sample_rate)
    offset = estimate_downbeat_offset(audio, bpm, beats_per_bar=beats_per_bar, sample_rate=sample_rate)
    results = []

    for bars in bars_list:
        bars = int(bars)
        length = bar_length_samples(bpm, beats_per_bar=beats_per_bar, bars=bars, sample_rate=sample_rate)
        if length > len(audio):
            continue
        start = find_best_window(audio, length, offset, one_bar, start_bar=start_bar)
        end = start + length
        full_seg = make_seamless_loop(audio[start:end], sample_rate=sample_rate)
        full_file = dest / f"loop_{bars}bar_full.wav"
        gain = write_audio(full_seg, full_file, "wav", mastering=mastering)

        entry = {
            "bars": bars,
            "bpm": bpm,
            "beats_per_bar": beats_per_bar,
            "start_sample": start,
            "length_samples": length,
            "duration_sec": round(length / sample_rate, 4),
            "full": full_file.name,
            "stems": {},
        }
        if stems:
            for stem_name, stem_audio in stems.items():
                if len(stem_audio) < end:
                    padded = np.zeros((end, 2), dtype=np.float32)
                    padded[: len(stem_audio)] = stem_audio
                    stem_slice = padded[start:end]
                else:
                    stem_slice = stem_audio[start:end]
                stem_seg = make_seamless_loop(stem_slice, sample_rate=sample_rate)
                stem_file = dest / f"loop_{bars}bar_{stem_name}.wav"
                write_audio(stem_seg, stem_file, "wav", gain=gain, mastering=mastering)
                entry["stems"][stem_name] = stem_file.name
        results.append(entry)
    return results
