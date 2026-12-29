"""Unit tests for Phase 3 MLX LoRA manager, LoRA dataset prep CLI, and sweep audition scorer."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import soundfile as sf

from acemusic.audio_output import RATE
from acemusic import lora_manager
from acemusic.sweep import score_audio_take, write_audition_sheet

TOOLS_DIR = Path(__file__).resolve().parents[1] / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
from lora_dataset_prep import prepare_dataset


class SweepAndLoraTest(unittest.TestCase):
    def test_lora_preset_registry_crud_and_launch_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = Path(tmp) / "lora_presets.json"
            lm_file = Path(tmp) / "dream_lm.safetensors"
            dit_file = Path(tmp) / "dream_dit.safetensors"
            lm_file.write_bytes(b"placeholder-lm")
            dit_file.write_bytes(b"placeholder-dit")

            saved = lora_manager.save_preset(
                "dream-sextape-v1",
                lm_lora=lm_file,
                lm_scale=0.85,
                dit_lora=dit_file,
                dit_scale=1.1,
                style_dna="dream-sextape-trilogy",
                validate_files=False,
                path=reg,
            )
            self.assertEqual(saved["style_dna"], "dream-sextape-trilogy")
            flags = lora_manager.resolve_launch_flags("dream-sextape-v1", path=reg)
            self.assertEqual(
                flags,
                ["--lora", str(lm_file), "--lora-scale", "0.85", "--dit-lora", str(dit_file), "--dit-lora-scale", "1.1"],
            )
            self.assertEqual(len(lora_manager.list_presets(style_dna="dream-sextape-trilogy", path=reg)), 1)
            self.assertTrue(lora_manager.delete_preset("dream-sextape-v1", path=reg))
            self.assertEqual(lora_manager.list_presets(path=reg), [])

    def test_lora_dataset_prep_slices_and_generates_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = Path(tmp) / "raw_stems"
            out_dir = Path(tmp) / "dataset"
            src_dir.mkdir()

            # Write a 12-second 44.1 kHz mono WAV to verify resampling -> 48 kHz stereo + slicing
            sr_in = 44100
            t = np.arange(sr_in * 12, dtype=np.float32) / sr_in
            tone = (0.3 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)
            sf.write(str(src_dir / "velvet_keys.wav"), tone, sr_in)

            manifest = prepare_dataset(
                src_dir,
                out_dir,
                style_dna="dream-love-hate",
                chunk_seconds=5.0,
            )
            self.assertEqual(manifest["format"], "acemusic-lora-dataset")
            self.assertEqual(manifest["clip_count"], 2)
            jsonl = (out_dir / "dataset.jsonl").read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(jsonl), 2)
            first = json.loads(jsonl[0])
            self.assertEqual(first["sample_rate"], RATE)
            self.assertEqual(first["channels"], 2)
            self.assertTrue((out_dir / first["audio"]).is_file())

    def test_sweep_scorer_detects_spectral_drift_and_writes_audition_sheet(self):
        n = RATE * 4
        t = np.arange(n, dtype=np.float32) / RATE
        # Healthy take: consistent spectrum and headroom
        healthy = (0.2 * np.sin(2.0 * np.pi * 440.0 * t) + 0.1 * np.sin(2.0 * np.pi * 6000.0 * t)).astype(np.float32)
        healthy_st = np.stack([healthy, healthy], axis=1)

        # Drifting take: loses all 6 kHz content in the second half + clips
        drifted = healthy.copy()
        drifted[n // 2 :] = 0.25 * np.sin(2.0 * np.pi * 440.0 * t[n // 2 :])
        drifted[:5000] = 1.0  # clipping
        drifted_st = np.stack([drifted, drifted], axis=1)

        s_good = score_audio_take(healthy_st, target_duration=4.0)
        s_bad = score_audio_take(drifted_st, target_duration=4.0)
        self.assertGreater(s_good["composite_score"], s_bad["composite_score"])
        self.assertLess(s_bad["spectral_drift_db"], -4.5)
        self.assertTrue(any("rolloff" in w for w in s_bad["warnings"]))

        with tempfile.TemporaryDirectory() as tmp:
            sheet = write_audition_sheet(
                [
                    {"id": "bad001", "seed": 2, "loop_depth": 2, "file": "bad.wav", "metrics": s_bad},
                    {"id": "good001", "seed": 1, "loop_depth": 3, "file": "good.wav", "metrics": s_good},
                ],
                tmp,
                title="Dream Sextape Sweep",
            )
            self.assertTrue(Path(sheet["html"]).is_file())
            self.assertTrue(Path(sheet["json"]).is_file())
            data = json.loads(Path(sheet["json"]).read_text(encoding="utf-8"))
            self.assertEqual(data["takes"][0]["id"], "good001")


if __name__ == "__main__":
    unittest.main()
