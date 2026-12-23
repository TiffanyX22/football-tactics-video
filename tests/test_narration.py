"""Verify audio fit, mixed levels and timebase handling without bundled recordings."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(os.getenv("SKILL_DIR", ROOT / "skills" / "football-tactics-video"))
sys.path.insert(0, str(SKILL / "scripts"))
from narration import RATE, mix, prepare


class NarrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        # A generated mono tone at a different rate makes sample counts testable.
        self.tone("cue.wav", .55)
        self.scene = {
            "_frames": 20, "timeline": [[0, 12], [.5, 12.5], [.7, 12.5], [2, 13.8]],
            "narration": [{"at": .5, "file": "cue.wav", "fit": True},
                          {"at": .7, "file": "cue.wav"}],
            "captions": [[.5, "看跑位"], [.7, "传球"]], "events": [[1, "kick"]],
            "tracks": {"p": {"points": [[12.5, .4, .7]], "show": [.2, .7]}},
            "focus": [[.5, .7]], "zones": [{"start": .5, "end": .7}],
            "arrows": [{"start": .7, "end": 1.2}],
            "measurements": [{"start": .5, "end": 1.4}]
        }

    def tone(self, file, duration, hz=440):
        samples = np.arange(round(duration * 16000))
        with wave.open(str(self.work / file), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes((10000 * np.sin(2 * np.pi * hz * samples / 16000)).astype("<i2"))

    def test_fit_preserves_source_clock_and_moves_later_cues(self):
        s = self.scene
        prepare(s, self.work, 10)
        self.assertEqual(s["_frames"], 24)
        self.assertEqual(s["timeline"], [[0, 12], [.5, 12.5], [1.1, 12.5], [2.4, 13.8]])
        self.assertEqual(s["tracks"]["p"]["show"], [.2, 1.1])
        self.assertEqual(s["tracks"]["p"]["points"], [[12.5, .4, .7]])
        self.assertEqual(s["focus"], [[.5, 1.1]])
        self.assertEqual(s["zones"][0]["end"], 1.1)
        self.assertEqual(s["arrows"][0]["start"], 1.1)
        self.assertEqual(s["measurements"][0]["end"], 1.8)
        self.assertEqual(s["captions"][1][0], 1.1)
        self.assertEqual(s["narration"][1]["at"], 1.1)
        self.assertEqual(s["events"][0][0], 1.4)

    def test_rejects_overlap_and_invalid_fit(self):
        self.scene["narration"][0]["fit"] = False
        with self.assertRaisesRegex(ValueError, "overlap"):
            prepare(self.scene, self.work, 10)
        self.scene["narration"] = [{"at": .1, "file": "cue.wav", "fit": True}]
        with self.assertRaisesRegex(ValueError, "freeze frame"):
            prepare(self.scene, self.work, 10)

    def test_voice_only_and_ducked_stereo_mix(self):
        self.tone("score.wav", 2, hz=100)
        prepare(self.scene, self.work, 10)
        data = {"fps": 10, "scenes": [{"_frames": 3}, self.scene, {"_frames": 3}]}
        for bg in (None, self.work / "score.wav"):
            work = self.work / ("music" if bg else "voice")
            work.mkdir()
            with wave.open(str(mix(data, bg, work)), "rb") as wav:
                self.assertEqual((wav.getframerate(), wav.getnchannels(), wav.getnframes()),
                                 (RATE, 2, 3 * RATE))
                audio = np.frombuffer(wav.readframes(3 * RATE), "<i2").reshape(-1, 2)
            x = audio[:, 0].astype(float) / 32768
            self.assertLess(np.max(np.abs(x)), 1)
            self.assertTrue(np.all(x[int(2.1 * RATE):] == 0))
            if bg:
                def music_level(t):
                    start = round(t * RATE)
                    chunk = x[start:start + RATE // 5]
                    return abs(np.fft.rfft(chunk)[20])  # 100 Hz energy
                self.assertLess(music_level(.9), .3 * music_level(.3))
            else:
                self.assertTrue(np.all(x[:round(.8 * RATE)] == 0))
                self.assertGreater(np.max(x[round(.8 * RATE):RATE]), .6)


if __name__ == "__main__":
    unittest.main()
