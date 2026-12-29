"""Unit tests for Phase 3 Style DNA catalog, blender, user overrides, and raw_caption bypass."""

import json
from pathlib import Path
import tempfile
import unittest

from acemusic.options import validate_options
from acemusic.style_dna import compose_prompt, get_preset, list_presets, load_catalog, parse_blend_specs


class StyleDnaTest(unittest.TestCase):
    def test_catalog_contains_all_requested_families_and_dream_eras(self):
        catalog = load_catalog()
        dream_eras = {
            "dream-love-hate",
            "dream-love-vs-money",
            "dream-love-king",
            "dream-1977",
            "dream-iv-play",
            "dream-crown-jewel",
            "dream-sextape-trilogy",
            "dream-sextape-4",
        }
        self.assertTrue(dream_eras.issubset(catalog.keys()))
        self.assertIn("stevie-classic-funk", catalog)
        self.assertIn("stevie-rhodes-ballad", catalog)
        self.assertGreaterEqual(len(list_presets(family="rnb-70s-2000s")), 5)
        self.assertGreaterEqual(len(list_presets(family="hiphop-90s-2010s")), 5)
        self.assertEqual(len(catalog), 20)

    def test_blending_and_token_budget(self):
        blends = parse_blend_specs(["stevie-rhodes-ballad:0.35", "hiphop-90s-boom-bap:0.25"])
        composed = compose_prompt(
            "dream-sextape-trilogy",
            blends=blends,
            user_notes="extra warm analog chorus on guitar",
            include_abc=True,
        )
        self.assertEqual(composed["style_dna"]["primary"], "dream-sextape-trilogy")
        self.assertEqual(len(composed["style_dna"]["blends"]), 2)
        self.assertTrue(composed["raw_caption"])
        self.assertEqual(composed["plan_caption"], composed["caption"])
        self.assertTrue(composed["plan_caption_prompt"])
        self.assertLessEqual(len(composed["caption"]), 950)
        self.assertIn("extra warm analog chorus", composed["caption"])
        self.assertIsNotNone(composed["abc_template"])
        self.assertIn("X:1", composed["abc_template"])

    def test_instrumental_mode_omits_vocal_dna(self):
        composed = compose_prompt("dream-love-hate", instrumental=True)
        self.assertIn("purely instrumental", composed["caption"])
        self.assertNotIn("falsetto", composed["caption"].lower())

    def test_user_custom_preset_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            custom = Path(tmp) / "my_palette.json"
            custom.write_text(
                json.dumps(
                    {
                        "id": "custom-cook-midnight",
                        "name": "Custom Cook Midnight Bounce",
                        "family": "custom",
                        "era": "2026",
                        "default_bpm": 78,
                        "default_key": "G minor",
                        "sonic_dna": "velvet late-night Rhodes, punchy 808 sub, crisp rimshot",
                    }
                ),
                encoding="utf-8",
            )
            preset = get_preset("custom-cook-midnight", extra_dir=tmp)
            self.assertEqual(preset["default_bpm"], 78)
            self.assertFalse(preset["builtin"])

    def test_raw_caption_option_normalizes_cleanly(self):
        opts = validate_options(
            {
                "caption": "glossy late-2000s synth-R&B, heavy 808, crisp claps, 76 BPM",
                "lyrics": "[Chorus]\nVelvet lights",
                "raw_caption": True,
            }
        )
        self.assertTrue(opts["raw_caption"])
        self.assertEqual(opts["plan_caption"], opts["caption"])
        self.assertTrue(opts["plan_caption_prompt"])

        # Default behavior without raw_caption stays untouched
        plain = validate_options({"caption": "warm soul ballad", "lyrics": ""})
        self.assertNotIn("raw_caption", plain)
        self.assertNotIn("plan_caption", plain)


if __name__ == "__main__":
    unittest.main()
