"""Unit tests for Phase 2 mastering profiles, 32-bit float WAV export, and opt-in tagging."""

from pathlib import Path
import tempfile
import unittest

import numpy as np
import soundfile as sf

from acemusic.audio_output import MASTERING_PROFILES, RATE, write_audio


def _sine_stereo(seconds=2.0, freq=220.0, amp=0.5):
    t = np.arange(int(RATE * seconds), dtype=np.float32) / RATE
    wave = (amp * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)
    return np.stack([wave, wave * 0.9], axis=1)


class MasteringAndTaggingTest(unittest.TestCase):
    def test_raw_and_raw32_headroom_without_soft_clip(self):
        audio = _sine_stereo(seconds=1.5, amp=0.8)
        with tempfile.TemporaryDirectory() as tmp:
            raw24 = Path(tmp) / "raw24.wav"
            raw32 = Path(tmp) / "raw32.wav"
            write_audio(audio, raw24, "wav", mastering="raw")
            write_audio(audio, raw32, "wav", mastering="raw32")

            info24 = sf.info(str(raw24))
            info32 = sf.info(str(raw32))
            self.assertEqual(info24.subtype, "PCM_24")
            self.assertEqual(info32.subtype, "FLOAT")

            data24, sr = sf.read(str(raw24))
            data32, _ = sf.read(str(raw32))
            self.assertEqual(sr, RATE)
            target_peak = 10.0 ** (-6.0 / 20.0)
            self.assertAlmostEqual(float(np.max(np.abs(data24))), target_peak, places=2)
            self.assertAlmostEqual(float(np.max(np.abs(data32))), target_peak, places=3)

    def test_mastering_profiles_relative_loudness_order(self):
        audio = _sine_stereo(seconds=2.0, amp=0.25)
        rms_by_profile = {}
        with tempfile.TemporaryDirectory() as tmp:
            for profile in ("default", "streaming", "loud"):
                out = Path(tmp) / f"{profile}.wav"
                write_audio(audio, out, "wav", mastering=profile)
                data, _ = sf.read(str(out))
                rms_by_profile[profile] = float(np.sqrt(np.mean(data * data)))
        self.assertLess(rms_by_profile["default"], rms_by_profile["streaming"])
        self.assertLess(rms_by_profile["streaming"], rms_by_profile["loud"])
        self.assertEqual(set(MASTERING_PROFILES), {"default", "streaming", "loud", "raw", "raw32"})

    def test_exports_are_tag_free_by_default_and_tagged_when_requested(self):
        from mutagen.flac import FLAC
        from mutagen.id3 import ID3, ID3NoHeaderError
        from mutagen.wave import WAVE

        audio = _sine_stereo(seconds=1.0, amp=0.4)
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Default exports stay tag-free
            plain_flac = Path(tmp) / "plain.flac"
            plain_mp3 = Path(tmp) / "plain.mp3"
            plain_wav = Path(tmp) / "plain.wav"
            write_audio(audio, plain_flac, "flac")
            write_audio(audio, plain_mp3, "mp3")
            write_audio(audio, plain_wav, "wav")

            f_plain = FLAC(str(plain_flac))
            self.assertEqual(dict(f_plain.tags or {}), {})
            with self.assertRaises(ID3NoHeaderError):
                ID3(str(plain_mp3))
            self.assertIsNone(WAVE(str(plain_wav)).tags)

            # 2. Opt-in tagging writes Title, Artist, BPM, Key, Lyrics, Cover
            cover = Path(tmp) / "cover.png"
            # Minimal valid 1x1 PNG header bytes for MIME detection test
            cover.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
            tags = {
                "title": "Midnight Silk",
                "artist": "Producer",
                "album": "Late Night Sessions",
                "bpm": 74,
                "key": "F# minor",
                "lyrics": "[Verse 1]\nVelvet lights on the boulevard",
                "cover_path": str(cover),
            }

            tagged_flac = Path(tmp) / "tagged.flac"
            tagged_mp3 = Path(tmp) / "tagged.mp3"
            tagged_wav = Path(tmp) / "tagged.wav"
            write_audio(audio, tagged_flac, "flac", tags=tags)
            write_audio(audio, tagged_mp3, "mp3", tags=tags)
            write_audio(audio, tagged_wav, "wav", tags=tags)

            f_tagged = FLAC(str(tagged_flac))
            self.assertEqual(f_tagged["TITLE"], ["Midnight Silk"])
            self.assertEqual(f_tagged["ARTIST"], ["Producer"])
            self.assertEqual(f_tagged["BPM"], ["74"])
            self.assertEqual(f_tagged["INITIALKEY"], ["F# minor"])
            self.assertEqual(len(f_tagged.pictures), 1)

            m_tagged = ID3(str(tagged_mp3))
            self.assertEqual(str(m_tagged["TIT2"]), "Midnight Silk")
            self.assertEqual(str(m_tagged["TBPM"]), "74")
            self.assertEqual(str(m_tagged["TKEY"]), "F# minor")

            w_tagged = WAVE(str(tagged_wav))
            self.assertIsNotNone(w_tagged.tags)
            self.assertEqual(str(w_tagged.tags["TIT2"]), "Midnight Silk")


if __name__ == "__main__":
    unittest.main()
