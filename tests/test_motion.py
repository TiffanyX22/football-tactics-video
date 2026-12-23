"""Camera tracking regressions with known transforms and no downloaded assets."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(os.getenv("SKILL_DIR", ROOT / "skills" / "football-tactics-video"))
SCRIPTS = (SKILL / "scripts").resolve()
sys.path.insert(0, str(SCRIPTS))
from motion import _estimate, apply_matrix, matrix_at, validate_camera


class CameraTests(unittest.TestCase):
    def test_interpolation_and_invalid_inputs(self):
        eye = np.eye(3).tolist()
        end = [[1, 0, -.4], [0, 1, .2], [0, 0, 1]]
        cam = [[0, eye], [2, end]]
        validate_camera(cam, 2)
        np.testing.assert_allclose(apply_matrix(matrix_at(cam, 1), [.5, .5]), [.3, .6])
        np.testing.assert_allclose(matrix_at(cam, 3), end)
        for bad in ([], [[0, eye], [0, eye]], [[0, [[0]*3]*2 + [[0, 0, 1]]]],
                    [[0, [[1, 0, 0], [0, 1, 0], [-2, 0, 1]]]], [[3, eye]]):
            with self.assertRaises(ValueError):
                validate_camera(bad, 2)

    def test_fit_recovers_zoom_despite_outliers(self):
        centers = np.array([x + 1j*y for x in (80, 240, 400, 560) for y in (80, 180, 280)])
        offsets = (centers - (320 + 180j)) * .03 + (5 - 8j)
        offsets[::5] = -13 + 9j
        fit = _estimate(centers, offsets, np.full(len(centers), 12.), 640, 360)
        np.testing.assert_allclose(apply_matrix(fit, [.8, .4]), [.809 + 5/640, .397 - 8/360])
        self.assertIsNone(_estimate(centers, offsets, np.zeros(len(centers)), 640, 360))

    def test_pan_with_fixed_scoreboard_and_moving_player(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            rng = np.random.default_rng(35)
            noise = rng.normal(0, 13, (540, 1320, 1))
            pitch = Image.fromarray(np.clip(noise + [32, 120, 62], 0, 255).astype(np.uint8))
            draw = ImageDraw.Draw(pitch)
            draw.line((680, 0, 680, 539), fill="white", width=4)
            draw.ellipse((565, 155, 795, 385), outline="white", width=3)
            with subprocess.Popen([
                    "ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                    "-s", "960x540", "-r", "20", "-i", "pipe:0", "-c:v", "libx264",
                    "-crf", "20", "-pix_fmt", "yuv420p", "pan.mp4"],
                    cwd=path, stdin=subprocess.PIPE) as encoder:
                for i in range(21):
                    x = round(17.5 * i)
                    frame = pitch.crop((x, 0, x+960, 540))
                    draw = ImageDraw.Draw(frame)
                    draw.rectangle((20, 5, 300, 55), fill="black")
                    draw.text((40, 25), "A 0 - 1 B", fill="white")
                    draw.ellipse((100+i*9, 220, 150+i*9, 310), fill="red")
                    encoder.stdin.write(frame.tobytes())
            self.assertEqual(encoder.returncode, 0)
            subprocess.run([sys.executable, str(SCRIPTS / "motion.py"), "pan.mp4", "pan.json",
                            "--start", "0", "--end", "1", "--reference", "0.5"],
                           cwd=path, capture_output=True, check=True, timeout=45)
            camera = json.loads((path / "pan.json").read_text())
            validate_camera(camera, 1.05)
            np.testing.assert_allclose(matrix_at(camera, .5), np.eye(3))
            for i in range(21):
                pos = apply_matrix(matrix_at(camera, i / 20), [505/960, .5])
                error = np.hypot(pos[0] * 960 - (680-round(17.5*i)), pos[1] * 540 - 270)
                self.assertLess(error, 6, f"drift at frame {i}")


if __name__ == "__main__":
    unittest.main()
