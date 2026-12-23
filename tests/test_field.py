"""Pitch geometry and rendering regressions for a known perspective camera."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(os.getenv("SKILL_DIR", ROOT / "skills" / "football-tactics-video"))
sys.path.insert(0, str((SKILL / "scripts").resolve()))
from field import Field, calibration, metres


# Synthetic 40 x 16 metre rectangle. The far edge occupies half as many pixels.
CORNERS = [[.1, .8, 0, 0], [.9, .8, 40, 0], [.3, .5, 0, 16], [.7, .5, 40, 16]]
SIZE = (640, 360)


def pan(dx):
    return [[1, 0, dx], [0, 1, 0], [0, 0, 1]]


def scene():
    return {
        "timeline": [[0, 0], [.5, .5], [1.5, .5], [2, 1]],
        "camera": [[0, pan(0)], [.5, pan(.15)], [1, pan(.10)]],
        "tracks": {"runner": {"kind": "player", "points": [[0, .2, .6], [1, .5, .6]]}},
        "arrows": [{"kind": "pass", "from": [.3, .6], "to": [.5, .6], "start": .5, "end": 1.5}],
        "zones": [{"kind": "risk", "start": .5, "end": 1.5,
                   "points": [[.22, .32], [.28, .32], [.28, .38], [.22, .38]]}],
        "measurements": [{"from": "runner", "to": [.5, .6], "start": .5, "end": 1.5}],
        "_pitch": calibration(CORNERS),
    }


class FieldTests(unittest.TestCase):
    def test_perspective_and_horizon(self):
        for marks in (CORNERS, CORNERS + [[.5, .6, 20, 8]]):
            H = calibration(marks)
            self.assertAlmostEqual(metres(H, [.1, .8], [.9, .8]), 40)
            self.assertAlmostEqual(metres(H, [.3, .5], [.7, .5]), 40)
            self.assertAlmostEqual(metres(H, [.3, .6], [.5, .6]), 15)
            self.assertAlmostEqual(metres(H, [.5, .8], [.5, .5]), 16)
            self.assertIsNone(metres(H, [.2, .1], [.5, .8]))
            self.assertIsNone(metres(H, [.5, .6], [.5, .6]))

    def test_reject_bad_landmarks(self):
        for bad in (CORNERS[:3], CORNERS[:3] + CORNERS[:1],
                    [[.1*i, .3, i, i] for i in range(4)],
                    CORNERS + [[.5, .6, 80, 8]], CORNERS + [[1.2, .7, 8, 7]],
                    CORNERS + [[.5, .6, float("nan"), 8]]):
            with self.subTest(landmarks=bad), self.assertRaises(ValueError):
                calibration(bad)

    def test_pan_and_hold(self):
        view = Field(scene(), np.eye(3))
        for at in (.5, .9, 1.4):
            image, target = view.frame(Image.new("RGB", SIZE), at, .5)
            # Runner moves .2 → .4 in reference coordinates, then the camera adds .15.
            np.testing.assert_allclose(target["tracks"]["runner"]["points"][-1], [.5, .45, .6])
            np.testing.assert_allclose(target["arrows"][0]["from"], [.45, .6])
            np.testing.assert_allclose(target["arrows"][0]["to"], [.65, .6])
            self.assertGreater(image.getpixel((256, 126))[0], 0)
            self.assertEqual(image.getpixel((160, 126)), (0, 0, 0))
        image, target = view.frame(Image.new("RGB", SIZE), 1.5, .5)
        self.assertEqual(target["arrows"], [])
        self.assertIsNone(image.getbbox())

    def test_zoom_changes_screen_geometry_but_not_metres(self):
        settings = scene()
        settings["zoom"] = {"center": [.35, .5], "scale": 1.5}
        view = Field(settings, np.eye(3))
        for at, a, b, zone in [(.5, [288, 216], [416, 216], (256, 126)),
                               (1, [272, 234], [464, 234], (224, 99))]:
            image, target = view.frame(Image.new("RGB", SIZE), at, .5)
            runner = np.array(target["tracks"]["runner"]["points"][-1][1:]) * SIZE
            np.testing.assert_allclose(runner, a)
            np.testing.assert_allclose(np.array(target["arrows"][0]["to"]) * SIZE, b)
            self.assertGreater(image.getpixel(zone)[0], 0)
            with patch("field._ruler") as ruler:
                target["_decorate"](image, {"runner": runner}, at, .5, None)
                ruler.assert_called_once()
                args = ruler.call_args.args
                np.testing.assert_allclose(args[1], a)
                np.testing.assert_allclose(args[2], b)
                self.assertAlmostEqual(args[3], 15)
                target["_decorate"](image, {}, at, .5, None)
                ruler.assert_called_once()


if __name__ == "__main__":
    unittest.main()
