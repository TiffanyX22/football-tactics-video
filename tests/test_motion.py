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
from motion import (_estimate, _patches, _shifts, apply_matrix, matrix_at,
                    reference_seconds, validate_camera)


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

    def test_robust_projective_fit_and_weak_patches(self):
        p = np.array([x+1j*y for x in (70, 180, 320, 450, 570) for y in (55, 145, 235, 320)])
        H = np.array([[1.03, -.02, .03], [.01, .99, -.02], [.08, -.055, 1]])
        q = np.array([apply_matrix(H, [z.real/640, z.imag/360]) for z in p])
        shifts = q[:, 0]*640 + 1j*q[:, 1]*360 - p
        shifts[::4] = 15 - 12j
        fit = _estimate(p, shifts, np.full(len(p), 10.), 640, 360)
        np.testing.assert_allclose(fit, H, atol=1.e-8)
        centers, features = _patches(640, 360)
        texture = features(np.full((360, 640, 3), [22, 117, 41], dtype="uint8"))
        self.assertIsNone(_estimate(centers, *_shifts(texture, texture), 640, 360))
        self.assertIsNone(reference_seconds([]))
        self.assertEqual(reference_seconds([[1, H.tolist()], [2, np.eye(3).tolist()]]), 2)

    def test_projective_warp_in_video(self):
        # Ground truth includes perspective, translation, shear and local scale.
        def pose(t):
            return np.eye(3) + t*np.array([[.065, -.08, .05], [.06, .025, -.05], [.12, -.08, 0]])

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            rng = np.random.default_rng(7)
            noise = rng.normal(0, 17, (540, 960, 1))
            field = Image.fromarray(np.clip(noise + [30, 130, 59], 0, 255).astype(np.uint8))
            paint = ImageDraw.Draw(field)
            paint.line((480, 0, 480, 539), fill="white", width=4)
            paint.ellipse((365, 155, 595, 385), outline="white", width=3)
            size = np.diag([960., 540., 1.])
            with subprocess.Popen([
                    "ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                    "-s", "960x540", "-r", "20", "-i", "pipe:0", "-c:v", "libx264",
                    "-crf", "17", "-pix_fmt", "yuv420p", "warp.mp4"],
                    cwd=path, stdin=subprocess.PIPE) as encoder:
                for i in range(21):
                    m = size @ np.linalg.inv(pose(i / 20)) @ np.linalg.inv(size)
                    frame = field.transform(field.size, Image.Transform.PERSPECTIVE,
                                            (m/m[2, 2]).ravel()[:8], Image.Resampling.BICUBIC)
                    draw = ImageDraw.Draw(frame)
                    draw.ellipse((100+i*9, 220, 150+i*9, 310), fill="red")
                    draw.rectangle((25, 5, 225, 45), fill="black")
                    encoder.stdin.write(frame.tobytes())
            self.assertEqual(encoder.returncode, 0)
            subprocess.run([sys.executable, str(SCRIPTS / "motion.py"), "warp.mp4", "camera.json",
                            "--end", "1", "--reference", "0.5", "--with-reference"],
                           cwd=path, capture_output=True, check=True, timeout=45)
            output = json.loads((path / "camera.json").read_text())
            self.assertEqual(output["reference"], .5)
            camera = output["camera"]
            validate_camera(camera, 1.05)
            self.assertEqual(reference_seconds(camera), .5)
            self.assertGreater(abs(camera[-1][1][2][0]), .02)
            self.assertGreater(abs(camera[-1][1][2][1]), .015)
            for i in range(21):
                t = i / 20
                truth = pose(t) @ np.linalg.inv(pose(.5))
                for xy in ((.2, .2), (.2, .8), (.5, .5), (.8, .2), (.8, .8)):
                    target = apply_matrix(truth, xy)
                    estimate = apply_matrix(matrix_at(camera, t), xy)
                    error = np.linalg.norm(np.subtract(estimate, target) * field.size)
                    self.assertLess(error, 5, f"drift at {t}s, {xy}")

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
