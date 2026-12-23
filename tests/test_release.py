"""End-to-end coverage for the new project options and portable output."""
import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

SKILL = Path(os.getenv("SKILL_DIR", Path(__file__).resolve().parents[1] / "skills" / "football-tactics-video"))
S = (SKILL / "scripts").resolve()
sys.path.insert(0, str(S))
import fonts
from render import finish


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)

    def cli(self, script, *args, fail=False):
        result = subprocess.run([sys.executable, str(S / script), *args], cwd=self.path,
                                timeout=60, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, not fail, result.stderr)
        return result.stderr

    def test_fallback_without_hardlinks(self):
        a, b = self.path / "a", self.path / "b"
        a.write_bytes(b"test")
        with patch("render.os.link", side_effect=OSError(errno.EPERM, "unsupported")):
            finish(a, b)
            a.write_bytes(b"do not replace")
            with self.assertRaises(FileExistsError):
                finish(a, b)
        self.assertEqual(b.read_bytes(), b"test")

    def test_font_fallback(self):
        real_font = Path(fonts.font_file())
        broken = self.path / "PingFang.ttc"
        broken.write_bytes(b"incomplete")
        with patch("fonts.candidates", return_value=[broken, real_font]):
            self.assertEqual(fonts.font_file(), str(real_font))
        with self.assertRaisesRegex(ValueError, "Noto Sans SC"):
            fonts.font_file(broken)

    def test_combined_edit(self):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=640x360:rate=20:duration=1", "play.mp4"],
                       cwd=self.path, check=True)
        self.cli("frames.py", "play.mp4", "zoom.jpg", "--at", ".55", "--crop",
                 ".25", ".25", ".75", ".75", "--grid", "--size", "960")
        with Image.open(self.path / "zoom.jpg") as im:
            self.assertEqual(im.size, (960, 540))
        self.cli("frames.py", "play.mp4", "bad.jpg", "--at", "1.1", fail=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=500:duration=0.5", "speech.wav"], cwd=self.path, check=True)
        cam = [[0, [[1,0,0],[0,1,0],[0,0,1]]], [1, [[1,0,.1],[0,1,0],[0,0,1]]]]
        (self.path / "camera.json").write_text(json.dumps(cam))
        scene = dict(clip="play.mp4", timeline=[[0,0],[.2,.2],[.4,.2],[1,.8]],
                     camera="camera.json", zoom={"scale":1.1}, scoreboard=[0,0,.3,.09],
                     captions=[[0,"拆解进攻"],[.2,"先看跑位\n再看出球"]],
                     narration=[dict(at=.2, file="speech.wav", fit=True)],
                     calibration=[[0,0,0,0],[0,1,0,20],[1,0,40,0],[1,1,40,20]],
                     measurements=[{"from":[.2,.5],"to":[.7,.5],"start":.2,"end":.4}],
                     zones=[dict(points=[[.4,.3],[.7,.5],[.6,.6]], start=.2, end=.4)])
        edit = dict(width=540, fps=10, format="portrait", action_crop="1:1", audio="silent",
                    intro=dict(title="直塞", duration=.3),
                    ratings=dict(duration=.4, players=[dict(name="前锋",score=8,reason="提前启动")]),
                    scenes=[scene])
        project = self.path / "edit.json"
        project.write_text(json.dumps(edit))
        self.cli("render.py", "edit.json", "out.mp4")
        info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                 "-show_chapters", "-of", "json", "out.mp4"], cwd=self.path))
        video, audio = info["streams"][:2]
        self.assertEqual((video["width"],video["height"],video["nb_frames"]), (540,960,"20"))
        self.assertAlmostEqual(float(audio["duration"]), 2, delta=.05)
        self.assertEqual(len(info["chapters"]), 3)
        self.assertAlmostEqual(float(info["chapters"][2]["start_time"]), 1.6)
        del scene["calibration"]
        project.write_text(json.dumps(edit))
        self.assertIn("require calibration", self.cli("render.py", "edit.json", "--check", fail=True))


if __name__ == "__main__":
    unittest.main()
