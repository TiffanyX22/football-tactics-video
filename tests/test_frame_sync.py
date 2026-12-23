"""Measure the foot ring against an independently moving target in decoded video."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np

SKILL = Path(os.getenv("SKILL_DIR", Path(__file__).resolve().parents[1] / "skills" / "football-tactics-video"))
sys.path.insert(0, str((SKILL / "scripts").resolve()))
from fonts import font_file
from overlay import draw_frame
from project import probe
from render import frames


class FrameSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.clip = Path(folder.name) / "pan.mp4"
        # An eight-pixel step makes a half-frame mismatch visible even at 640 px.
        video = np.empty((50, 360, 640, 3), dtype=np.uint8)
        video[:] = (22, 122, 75)
        for i, frame in enumerate(video):
            x = 64 + 8*i
            frame[140:180, x-5:x+6] = (240, 34, 51)
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", "640x360", "-r", "25", "-i", "pipe:0", "-c:v", "libx264",
            "-preset", "ultrafast", "-crf", "0", "-pix_fmt", "yuv444p", str(cls.clip)
        ], input=video.tobytes(), check=True, timeout=30)
        cls.info = probe(cls.clip)

    def check_pan(self, start, speed, expected):
        scene = {"_input": self.clip, "_info": self.info, "_frames": 25,
                 "timeline": [[0, start], [1, start + speed]],
                 "tracks": {"p": {"kind": "player",
                            "points": [[0, 64/640, .5], [2, 464/640, .5]]}}}
        targets, offsets = [], []
        for image, annotations, at, source in frames(scene, 640, 360, 25):
            marked = draw_frame(image, annotations, at, source, 0, None)
            r, g, b = np.asarray(marked)[140:200].transpose(2, 0, 1)
            # Measure the kit above the feet, then the outer edges of the mint ring.
            kit = np.nonzero((r[:20] > 150) & (g[:20] < 90))[1]
            ring = np.nonzero((r < 190) & (g > 190) & (b > 170))[1]
            self.assertTrue(kit.size and ring.size, f"Missing target or ring at {at}s")
            targets.append((kit.min() + kit.max()) / 2)
            offsets.append((ring.min() + ring.max()) / 2 - targets[-1])

        self.assertLess(np.max(np.abs(np.diff(offsets))), 2, "Ring jitter in pixels")
        self.assertLess(np.max(np.abs(offsets)), 2, "Constant seek error in pixels")
        np.testing.assert_allclose(targets, 64 + 8*expected, rtol=0, atol=1)

    def test_normal_speed_half_frame_start(self):
        # 0.5 s is frame 12.5. Select 13 and advance once per output frame.
        self.check_pan(.5, 1, 13 + np.arange(25))

    def test_half_speed_between_frame_seek(self):
        # A 0.5 s preroll lands between frames. Expect 25, 26, 26, 27, 27, ...
        self.check_pan(1, .5, 25 + (np.arange(25) + 1)//2)

    def test_output_cues_advance_on_repeated_frame(self):
        scene = {"_input": self.clip, "_info": self.info, "_frames": 4,
                 "timeline": [[0, .48], [.08, .56]],
                 "captions": [[.04, "出球"]],
                 "arrows": [{"kind": "shot", "start": .03, "end": .06,
                             "from": [.2, .2], "to": [.8, .2]}]}
        font = font_file()
        times, arrows, captions = [], [], []
        for image, annotations, at, source in frames(scene, 640, 360, 50):
            times.append((at, source))
            pixels = np.asarray(draw_frame(image, annotations, at, source, 0, font))
            arrows.append(pixels[:120, :, 0].max() > 200)
            captions.append(pixels[362:-4, :, 0].max() > 200)
        np.testing.assert_allclose(times, [[0, .48], [.02, .52], [.04, .52], [.06, .56]])
        self.assertEqual(arrows, [False, False, True, False])
        self.assertEqual(captions, [False, False, True, True])

    def test_hold_at_end_uses_last_decoded_time(self):
        scene = {"_input": self.clip, "_info": self.info, "_frames": 4,
                 "timeline": [[0, 1.96], [.08, 2], [.16, 2]]}
        times = [source for _, _, _, source in frames(scene, 640, 360, 25)]
        self.assertEqual(times, [49/25] * 4)


if __name__ == "__main__":
    unittest.main()
