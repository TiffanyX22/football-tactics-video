"""Regression tests for mobile framing, camera time bases and calibration feedback."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

SKILL = Path(os.getenv("SKILL_DIR", Path(__file__).resolve().parents[1] / "skills" / "football-tactics-video"))
sys.path.insert(0, str((SKILL / "scripts").resolve()))
import field
import fonts
import overlay
from motion import apply_matrix, validate_camera
from project import setup_camera, setup_crop, validate_scene


IDENTITY = np.eye(3).tolist()
SHIFT = [[1, 0, .1], [0, 1, 0], [0, 0, 1]]
PITCH = [[0, 0, 0, 0], [1, 0, 40, 0], [0, 1, 0, 20], [1, 1, 40, 20]]


def scene():
    return {"_info": (640, 360, 25, 2), "timeline": [[0, 0], [.5, .5], [1.5, .5], [3, 2]],
            "tracks": {"b": {"kind": "ball", "points": [[0, .3, .5], [2, .3, .5]]},
                       "p": {"kind": "player", "points": [[0, .7, .5], [2, .7, .5]]}},
            "measurements": [{"start": .5, "end": 1.5, "from": "b", "to": "p"}],
            "_pitch": field.calibration(PITCH)}


def view(s, option="4:5"):
    setup_crop(s, {"format": "portrait", "action_crop": option}, "Scene 1")
    return field.Field(s, np.eye(3), 1080)


class FramingTests(unittest.TestCase):
    def test_both_ends_fit_without_changing_distance(self):
        v = view(scene())
        image, target = v.frame(Image.new("RGB", (640, 360)), 1, .5)
        self.assertEqual(image.size, (1080, 1350))
        self.assertEqual(set(target["tracks"]), {"b", "p"})
        with patch("field._ruler") as ruler:
            v.decorate(image, target["tracks"], 1, .5, None)
            ruler.assert_called_once()
            self.assertAlmostEqual(ruler.call_args.args[3], 16)
            self.assertTrue(ruler.call_args.kwargs["portrait"])

    def test_follow_track_across_frame_and_missing_initial_points(self):
        s = scene()
        s["tracks"]["b"]["points"] = [[.25, .25, .5], [2, .75, .5]]
        v = view(s, {"aspect": "1:1", "follow": "b", "zoom": 1.25})
        frame = Image.new("RGB", (640, 360))
        positions = []
        for t in (0, .4, 1, 2, 3):
            image, matrix = v.crop.apply(frame, t, np.eye(3))
            self.assertEqual(image.size, (1080, 1080))
            positions.append(apply_matrix(np.linalg.inv(matrix), [.5, .5])[0])
        self.assertLess(positions[0], .28)
        self.assertGreater(positions[-1], .71)
        self.assertTrue(np.all(np.diff(positions) >= -1e-6))

    def test_zoom_center_in_reference_space(self):
        s = scene()
        s.update(camera=[[0, IDENTITY], [.5, SHIFT]], zoom={"scale": 1.5, "center": [.65, .4]})
        v = view(s, {"center": [.3, .5]})
        for at, center in ((.5, [.3, .5]), (1, [.65, .4]), (1.5, [.3, .5])):
            v.frame(Image.new("RGB", (640, 360)), at, .5)
            np.testing.assert_allclose(apply_matrix(v.view, center), [.5, .5], atol=.005)

    def test_crop_constraints_and_scene_override(self):
        for option in ["9:16", True, {"follow": "absent"}, {"zoom": 0},
                       {"follow": "b", "center": [.5, .4]}, {"center": [1.2, .5]}]:
            with self.subTest(option=option), self.assertRaises(ValueError):
                view(scene(), option)
        with self.assertRaisesRegex(ValueError, "portrait"):
            setup_crop(scene(), {"action_crop": "4:5"}, "Scene 3")
        s = dict(scene(), action_crop=False)
        setup_crop(s, {"format": "portrait", "action_crop": "4:5"}, "Scene 3")
        self.assertNotIn("_action_crop", s)
        self.assertTrue(s["_portrait"])

    def test_portrait_name_and_measurement_size(self):
        font = fonts.font_file()
        for height in (608, 1080, 1350):
            img = Image.new("RGB", (1080, height))
            players = [({"_name": "p", "number": "17", "label": "中场球员" * 10},
                        (540, 400), "#FFFFFF")]
            with patch("overlay._center", wraps=overlay._center) as center:
                overlay._labels(img, players, font, {}, 0, portrait=True)
                self.assertEqual(center.call_count, 2)
                for call in center.call_args_list:
                    self.assertGreaterEqual(call.args[3].size, 32)
                self.assertTrue(center.call_args.args[2].endswith("…"))
            with patch("field._center", wraps=field._center) as text:
                field._ruler(img, (100, 200), (800, 100), 12, font, {}, portrait=True)
                self.assertGreaterEqual(text.call_args.args[3].size, 32)


class DiagnosticTests(unittest.TestCase):
    def test_measurement_warnings_use_source_seconds_and_visible_holds(self):
        def warnings_for(s, base=Path(".")):
            log = io.StringIO()
            with contextlib.redirect_stderr(log):
                setup_camera(s, base, 4, "Scene 2")
            return log.getvalue()

        poses = [[0, SHIFT], [1, IDENTITY], [2, SHIFT]]
        timeline = [[0, 0], [.2, .4], [1, .4], [1.1, .5], [2.1, .5],
                    [2.8, 1.5], [4, 1.5], [4.5, 1.51], [5, 1.51]]
        s = dict(timeline=timeline, measurements=[{"start": .2, "end": 5}])
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            obj = {"reference": 1, "camera": poses}
            (base / "camera.json").write_text(json.dumps(obj))
            for camera in (poses, obj, "camera.json"):
                output = warnings_for(dict(s, camera=camera), base)
                self.assertEqual(output.count("Warning"), 2)
                self.assertIn("Scene 2: measurements at freeze 0.400s", output)
                self.assertIn("1.510s", output)
        self.assertEqual(warnings_for(dict(s, camera=poses, measurements=[])), "")
        m = [{"start": 1, "end": 4.5}]
        self.assertEqual(warnings_for(dict(s, camera=poses, measurements=m)), "")
        self.assertEqual(warnings_for(dict(s, reference=1)).count("Warning"), 2)
        self.assertEqual(warnings_for(s), "")
        with self.assertRaisesRegex(ValueError, "disagrees"):
            warnings_for(dict(s, camera=obj, reference=0))
        with self.assertRaisesRegex(ValueError, "identity"):
            warnings_for(dict(s, camera=poses, reference=0))

    def test_bad_camera_between_keys(self):
        # Both endpoints are invertible, but the transition collapses at 25%.
        with self.assertRaisesRegex(ValueError, "singular"):
            validate_camera([[0, IDENTITY], [1, [[-3,0,2],[0,-2,1],[0,0,1]]]], 1)

    def test_worst_landmark_contains_scene_point_and_metres(self):
        marks = [[x, y, x*40, y*20] for y in (.1, .5, .9) for x in (.1, .5, .9)]
        marks[4][2] += 3
        with self.assertRaises(ValueError) as error:
            validate_scene(dict(timeline=[[0, 0], [1, 1]], calibration=marks), 1, 25, "Scene 3")
        for expected in ("Scene 3", "landmark #5", "calibration[4]", "[0.5, 0.5]",
                         " m.", "Expected [23, 10]", "projected"):
            self.assertIn(expected, str(error.exception))
        marks[4][0] = 1.2
        with self.assertRaisesRegex(ValueError, "Landmark #5"):
            field.calibration(marks)


if __name__ == "__main__":
    unittest.main()
