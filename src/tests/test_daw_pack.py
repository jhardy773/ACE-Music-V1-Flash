"""Unit tests for Phase 2 bar-grid loop cutter and Logic Pro / Cook DAW Pack exporter."""

import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import soundfile as sf

from acemusic.audio_output import RATE
from acemusic.daw_pack import export_daw_pack, pack_folder_name
from acemusic.loop_cutter import bar_length_samples, cut_loops, make_seamless_loop


def _click_track(seconds=16.0, bpm=120.0):
    """Stereo test signal with clear beat impulses at `bpm` plus a steady pad."""
    n = int(RATE * seconds)
    t = np.arange(n, dtype=np.float32) / RATE
    pad = 0.15 * np.sin(2.0 * np.pi * 110.0 * t)
    beat_samples = int(round((60.0 / bpm) * RATE))
    clicks = np.zeros(n, dtype=np.float32)
    for pos in range(0, n, beat_samples):
        end = min(n, pos + 240)
        clicks[pos:end] += 0.5 * np.exp(-np.arange(end - pos) / 40.0)
    sig = (pad + clicks).astype(np.float32)
    return np.stack([sig, sig], axis=1)


class LoopCutterAndDawPackTest(unittest.TestCase):
    def test_bar_length_and_seamless_loop(self):
        # 120 BPM, 4/4 -> 1 bar = 2.0 s = 96,000 samples; 4 bars = 384,000 samples
        self.assertEqual(bar_length_samples(120.0, 4, 4), 4 * 2 * RATE)
        seg = np.ones((RATE, 2), dtype=np.float32) * 0.5
        looped = make_seamless_loop(seg, fade_ms=4.0)
        self.assertEqual(looped.shape, seg.shape)
        self.assertLessEqual(float(np.max(np.abs(looped))), 1.0)

    def test_cut_loops_synchronized_stems(self):
        audio = _click_track(seconds=18.0, bpm=120.0)
        drums = audio * 0.6
        bass = audio * 0.4
        with tempfile.TemporaryDirectory() as tmp:
            loops = cut_loops(
                audio,
                bpm=120.0,
                out_dir=tmp,
                bars_list=(4,),
                stems={"drums": drums, "bass": bass},
                mastering="raw",
            )
            self.assertEqual(len(loops), 1)
            entry = loops[0]
            self.assertEqual(entry["bars"], 4)
            self.assertEqual(entry["length_samples"], bar_length_samples(120.0, 4, 4))
            full_data, sr = sf.read(str(Path(tmp) / entry["full"]))
            drums_data, _ = sf.read(str(Path(tmp) / entry["stems"]["drums"]))
            self.assertEqual(sr, RATE)
            self.assertEqual(len(full_data), entry["length_samples"])
            self.assertEqual(len(drums_data), entry["length_samples"])

    def test_daw_pack_folder_layout_and_manifest(self):
        self.assertEqual(pack_folder_name("Midnight Silk!", bpm=74.2, keyscale="F# minor"), "74bpm_F#min_Midnight_Silk")
        self.assertEqual(pack_folder_name("Velvet Groove", bpm=92, keyscale="B♭ major"), "92bpm_Bbmaj_Velvet_Groove")

        audio = _click_track(seconds=16.0, bpm=120.0)
        abc = "X:1\nT:Midnight Silk\nM:4/4\nQ:1/4=120\nK:F#m\n|: F2 A2 c2 e2 :|\n"
        with tempfile.TemporaryDirectory() as tmp:
            manifest = export_daw_pack(
                audio,
                tmp,
                title="Midnight Silk",
                song_id="abc12345",
                bpm=120.0,
                keyscale="F# minor",
                timesignature="4/4",
                lyrics="[Chorus]\nLate night velvet",
                abc=abc,
                stems={"vocals": audio * 0.3, "drums": audio * 0.4, "bass": audio * 0.2, "other": audio * 0.1},
                stem_model="htdemucs",
                master_profile="streaming",
                include_float32=True,
                loop_bars=(4,),
            )
            pack_dir = Path(manifest["folder"])
            self.assertTrue((pack_dir / "manifest.json").is_file())
            self.assertTrue((pack_dir / manifest["files"]["master"]).is_file())
            self.assertTrue((pack_dir / manifest["files"]["raw_24bit"]).is_file())
            self.assertTrue((pack_dir / manifest["files"]["raw_32f"]).is_file())
            self.assertEqual(set(manifest["stems"].keys()), {"vocals", "drums", "bass", "other"})
            for rel in manifest["stems"].values():
                self.assertTrue((pack_dir / rel).is_file())
            self.assertEqual(len(manifest["loops"]), 1)
            self.assertTrue((pack_dir / manifest["loops"][0]["full"]).is_file())
            self.assertTrue((pack_dir / manifest["score"]["abc"]).is_file())
            self.assertTrue((pack_dir / "lyrics.txt").is_file())

            loaded = json.loads((pack_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(loaded["format"], "acemusic-daw-pack")
            self.assertEqual(loaded["daw_targets"], ["Logic Pro", "Cook"])


if __name__ == "__main__":
    unittest.main()
