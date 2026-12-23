"""Offline CLI tests using temporary footage. Run with python -m unittest discover -s tests."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(os.getenv("SKILL_DIR", ROOT / "skills" / "football-tactics-video"))
RENDER = SKILL / "scripts" / "render.py"


class PipelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.make_clip("play.mp4", "320x180")
        self.scene = {"clip": "play.mp4", "title": "传球",
                      "timeline": [[0, 0], [0.2, 0.2], [0.7, 0.2], [1, 0.5]]}
        self.edit = {"width": 480, "fps": 10, "audio": "silent", "scenes": [self.scene]}

    def make_clip(self, name, size):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        f"testsrc2=size={size}:rate=10:duration=1", name],
                       cwd=self.work, check=True)

    def render(self, *args, fail=False):
        (self.work / "edit.json").write_text(json.dumps(self.edit), encoding="utf-8")
        cmd = [sys.executable, str(RENDER.resolve()), str(self.work / "edit.json"), *args]
        if os.getenv("CJK_FONT"):
            cmd.extend(["--font", os.environ["CJK_FONT"]])
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=self.work, timeout=60)
        self.assertEqual(result.returncode == 0, not fail, result.stderr)
        return result.stderr

    def inspect(self):
        return json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_streams", "-show_chapters",
            "-of", "json", "out.mp4"], cwd=self.work))

    def test_contact_sheet(self):
        cmd = [sys.executable, str(RENDER.with_name("frames.py").resolve()), "play.mp4",
               "sheet.jpg", "--start", "0.1", "--end", "0.9", "--step", "0.2", "--grid"]
        subprocess.run(cmd, cwd=self.work, capture_output=True, check=True, timeout=30)
        from PIL import Image
        with Image.open(self.work / "sheet.jpg") as sheet:
            self.assertEqual(sheet.size, (1104, 676))
            sheet.verify()

    def test_hold_and_silent_output(self):
        self.render("--check")
        self.render("out.mp4")
        streams = self.inspect()["streams"]
        self.assertFalse(any(s["codec_type"] == "audio" for s in streams))
        video = next(s for s in streams if s["codec_type"] == "video")
        self.assertEqual((video["codec_name"], video["width"], video["height"]),
                         ("h264", 480, 302))
        # Exclude the progress strip and allow small H.264 reconstruction differences.
        raw = subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", "out.mp4", "-vf", "crop=480:268:0:0",
            "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"], cwd=self.work)
        frames = np.frombuffer(raw, dtype=np.uint8).reshape(10, 268, 480).astype(float)
        self.assertLess(np.abs(frames[2] - frames[6]).mean(), 1)
        self.assertGreater(np.abs(frames[2] - frames[9]).mean(), 2)
        before = (self.work / "out.mp4").read_bytes()
        self.render("out.mp4", fail=True)
        self.assertEqual((self.work / "out.mp4").read_bytes(), before)

    def test_mixed_clips_with_sound_and_graphics(self):
        self.make_clip("shot.gif", "160x160")
        self.edit["audio"] = "auto"
        self.edit["scenes"].append({
            "clip": "shot.gif", "timeline": [[0, 0.2], [0.6, 0.8]], "title": "射门",
            "tracks": {
                "p": {"kind": "player", "label": "前锋", "number": 9,
                      "points": [[0.2, 0.2, 0.7], [0.8, 0.5, 0.7]]},
                "b": {"kind": "ball", "points": [[0.2, 0.3, 0.7], [0.4, None, None],
                                                 [0.5, 0.7, 0.5], [0.8, 0.9, 0.4]]}},
            "focus": [[0, 0.5]], "captions": [[0, "打向远角"]],
            "arrows": [{"kind": "shot", "from": "p", "to": [0.9, 0.4], "start": 0, "end": 0.6}],
            "events": [[0.1, "kick"], [0.5, "goal"]]})
        self.render("out.mp4")
        info = self.inspect()
        audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
        self.assertEqual((audio["codec_name"], audio["channels"], audio["sample_rate"]),
                         ("aac", 2, "48000"))
        self.assertAlmostEqual(float(audio["duration"]), 1.6, delta=0.05)
        chapters = info["chapters"]
        self.assertEqual([c["tags"]["title"] for c in chapters], ["传球", "射门"])
        self.assertAlmostEqual(float(chapters[1]["start_time"]), 1)
        self.assertAlmostEqual(float(chapters[1]["end_time"]), 1.6)

    def test_reject_invalid_track_and_timeline(self):
        self.scene["arrows"] = [{"kind": "pass", "from": "missing", "to": [0.3, 0.7],
                                 "start": 0, "end": 0.7}]
        self.assertIn("missing track", self.render("--check", fail=True))
        del self.scene["arrows"]
        self.scene["timeline"] = [[0, 0.2], [1, 0.1]]
        self.assertIn("nondecreasing", self.render("--check", fail=True))


if __name__ == "__main__":
    unittest.main()
