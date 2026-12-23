"""The optional macOS generator can be tested without a speech synthesizer."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SKILL = Path(os.getenv("SKILL_DIR", Path(__file__).resolve().parents[1] / "skills" / "football-tactics-video"))
SCRIPTS = (SKILL / "scripts").resolve()
sys.path.insert(0, str(SCRIPTS))
import say


class SayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.src = self.base / "project.json"
        self.out = self.base / "mix" / "voiced.json"
        self.scene = {"clip": "play.mp4", "timeline": [[0, 0], [.2, .2], [.3, .2], [1, .9]],
                      "captions": [[0, "启动"], [.2, "传球"], [.7, ""]]}
        self.data = {"fps": 10, "scenes": [self.scene]}

    def save(self, video=True):
        self.src.write_text(json.dumps(self.data), encoding="utf-8")
        if video:
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=c=green:s=320x180:r=10:d=1", str(self.base / "play.mp4")],
                           check=True)

    def test_dry_run_without_video_or_say(self):
        self.save(video=False)
        p = subprocess.run([sys.executable, str(SCRIPTS / "say.py"), str(self.src),
                            str(self.out), "--dry-run"], capture_output=True, text=True, check=True)
        self.assertIn("0s  fit=False  启动", p.stdout)
        self.assertIn("0.2s  fit=True  传球", p.stdout)
        self.assertEqual(len(p.stdout.splitlines()), 2)
        self.assertFalse(self.out.parent.exists())

    def test_native_command_contract_and_rebased_paths(self):
        self.scene.update(camera="poses.json",
                          say=[{"at": .2, "text": "-x '中文' $(false)\n传球"}])
        (self.base / "poses.json").write_text("[[0,[[1,0,0],[0,1,0],[0,0,1]]]]")
        self.save()
        before = self.src.read_bytes()
        # Real subprocess, fake speech. The renderer sees a short valid AIFF.
        stub = self.base / "mock say"
        stub.write_text("""#!/usr/bin/env python3
import subprocess, sys
args = sys.argv[1:]
assert args[:5] == ['-v','Tingting','-r','200','-o'] and args[6:] == ['-f','-']
assert sys.stdin.buffer.read().decode('utf-8') == "-x '中文' $(false) 传球"
subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=d=0.4',args[5]],check=True)
""", encoding="utf-8")
        stub.chmod(0o700)
        with patch.object(say, "SAY", str(stub)):
            say.generate(self.src, self.out, rate=200)
            with self.assertRaisesRegex(ValueError, "unused"):
                say.generate(self.src, self.out, rate=200)
        self.assertEqual(before, self.src.read_bytes())
        raw = json.loads(self.out.read_text(encoding="utf-8"))["scenes"][0]
        self.assertEqual(raw["clip"], "../play.mp4")
        self.assertEqual(raw["camera"], "../poses.json")
        self.assertEqual(raw["narration"], [{"file": "voiced-voice/scene-01-line-01.aiff",
                                             "at": .2, "fit": True}])
        self.assertNotIn("say", raw)
        self.assertEqual(raw["timeline"], self.scene["timeline"])
        self.assertEqual(say.load(self.out)["scenes"][0]["_frames"], 13)

    def test_skip_existing_voice_and_reject_conflict(self):
        self.data["audio"] = "music.m4a"
        other = {"clip": "next.mp4", "narration": [{"at": 0, "file": "original.wav"}]}
        self.data["scenes"].append(other)
        self.save(video=False)
        data, _, jobs = say.plan(self.src, self.out)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(data["audio"], "../music.m4a")
        self.assertEqual(data["scenes"][1]["narration"][0]["file"], "../original.wav")
        other["say"] = [{"at": 0, "text": "冲突"}]
        self.save(video=False)
        with self.assertRaisesRegex(ValueError, "existing narration"):
            say.plan(self.src, self.out)

    @unittest.skipIf(os.name == "nt", "Directory symlinks may require elevated privileges")
    def test_project_and_output_use_different_paths_to_same_directory(self):
        # Mirror /var -> /private/var on a macOS runner. The CLI resolves the
        # input project, while the new output may still use the symlink.
        real = self.base / "private" / "var"
        real.mkdir(parents=True)
        alias = self.base / "var"
        alias.symlink_to(real, target_is_directory=True)
        self.src = real / "project.json"
        self.save(video=False)
        output = alias / "mix" / "voiced.json"
        data, _, _ = say.plan(self.src.resolve(), output)
        self.assertEqual(data["scenes"][0]["clip"], "../play.mp4")

    def test_failure_does_not_leave_project_or_partial_clips(self):
        self.save(video=False)
        with patch.object(say, "SAY", sys.executable), patch("say.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 1, stderr=b"bad voice")
            with self.assertRaisesRegex(ValueError, "bad voice"):
                say.generate(self.src, self.out)
            self.assertEqual(list(self.out.parent.iterdir()), [])
        self.scene["say"] = [{"at": 0, "text": "未定格", "fit": True}]
        self.save(video=False)
        with self.assertRaisesRegex(ValueError, "freeze"):
            say.plan(self.src, self.out)

    @unittest.skipUnless(sys.platform == "darwin" and os.getenv("RUN_MACOS_SAY") == "1",
                         "Opt in on a Mac with RUN_MACOS_SAY=1")
    def test_macos_tingting(self):
        voices = subprocess.check_output([say.SAY, "-v", "?"], text=True)
        if not any(line.strip().startswith("Tingting ") for line in voices.splitlines()):
            self.skipTest("Tingting is not installed on this Mac")
        self.scene["say"] = [{"at": .2, "text": "看前锋的跑位。"}]
        self.save()
        subprocess.run([sys.executable, str(SCRIPTS / "say.py"), str(self.src), str(self.out)],
                       check=True, timeout=60)
        cue = say.load(self.out)["scenes"][0]["narration"][0]
        self.assertGreater(cue["_samples"], 0)


if __name__ == "__main__":
    unittest.main()
