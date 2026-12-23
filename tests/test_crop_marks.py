"""Measure visible tactical rings against the same player's height after cropping."""
import os
from pathlib import Path
import sys
import unittest

import numpy as np
from PIL import Image, ImageDraw

SKILL = Path(os.getenv("SKILL_DIR", Path(__file__).resolve().parents[1] / "skills" / "football-tactics-video"))
sys.path.insert(0, str((SKILL / "scripts").resolve()))
from field import Field
from overlay import draw_frame
from project import setup_crop


def measure(crop=None, push=1):
    # Red kit and a white ball, on green turf. Both stay inside even the tightest crop.
    raw = Image.new("RGB", (1280, 720), "#167A4B")
    draw = ImageDraw.Draw(raw)
    draw.rectangle((565, 281, 587, 360), fill="#F02233")
    draw.ellipse((696, 352, 712, 368), fill="white")
    scene = {"_info": (1280, 720, 25, 1), "timeline": [[0, 0], [1, 0]],
             "tracks": {"p": {"kind": "player", "points": [[0, .45, .5]]},
                        "b": {"kind": "ball", "points": [[0, .55, .5]]}},
             "zoom": {"scale": push}}
    if crop:
        setup_crop(scene, {"format": "portrait", "action_crop": crop}, "Scene 1")
    field = Field(scene, np.eye(3), 1080 if crop else 1280)
    frame, annotations = field.frame(raw, .5, 0)
    red, green, _ = np.asarray(frame).transpose(2, 0, 1)
    height = np.ptp(np.nonzero((red > 150) & (green < 90))[0]) + 1
    marked = draw_frame(frame, annotations, .5, 0, 0, None)
    r, g, b = np.asarray(marked)[:frame.height].transpose(2, 0, 1)
    # Horizontal span still measures the full ring when boots obscure its centre.
    foot = (r < 190) & (g > 190) & (b > 170)
    ball = (r > 190) & (g > 155) & (b < 150)
    middle = frame.width // 2
    radii = [(np.ptp(np.nonzero(mask)[1]) + 1) / 2
             for mask in (foot[:, :middle], ball[:, middle:])]
    return height, np.array(radii) / height


class CropMarkTests(unittest.TestCase):
    def test_ring_radii_relative_to_player_height(self):
        original_height, original_ratios = measure()
        for zoom, push in ((1, 1), (1.5, 1), (1, 1.3), (1.4, 1.3)):
            with self.subTest(zoom=zoom, push=push):
                height, ratios = measure({"aspect": "4:5", "zoom": zoom}, push)
                self.assertAlmostEqual(height / original_height, 1350 / 720 * zoom * push, delta=.02)
                np.testing.assert_allclose(ratios, original_ratios, rtol=.05,
                                           err_msg="Relative foot and ball ring radii changed")

    def test_arrow_and_trail_widths_in_pixels(self):
        # Sample the solid shaft and the second segment of the fading trail.
        # The paths have no vertical component, so column spans measure width.
        for aspect, zoom, magnification in (("4:5", 1, 1350/720), ("4:5", 1.6, 3),
                                            ("1:1", 1.5, 2.25)):
            with self.subTest(aspect=aspect, zoom=zoom):
                raw = Image.new("RGB", (1280, 720), "black")
                scene = {"_info": (1280, 720, 25, 1), "timeline": [[0, 0], [1, 1]],
                         "tracks": {"ball": {"kind": "ball", "points": [
                             [.2, .38, .6], [.5, .62, .6]]}},
                         "arrows": [{"kind": "pass", "start": 0, "end": 1,
                                     "from": [.4, .4], "to": [.6, .4]}]}
                setup_crop(scene, {"format": "portrait", "action_crop": {
                    "aspect": aspect, "zoom": zoom, "center": [.5, .5]}}, "Scene 1")
                field = Field(scene, np.eye(3), 1080)
                frame, annotations = field.frame(raw, .5, .5)
                pixels = np.asarray(draw_frame(frame, annotations, .5, .5, 0, None))
                y = frame.height // 2
                x = round(540 + (.12 - .24*1.5/11)*1280*magnification)
                arrow = np.count_nonzero(pixels[:y, 540, 0] > 120)
                trail = np.count_nonzero(pixels[y:frame.height, x, 0] > 120)
                self.assertAlmostEqual(arrow, 4*magnification, delta=1)
                self.assertAlmostEqual(trail, 4*magnification*10/12, delta=1)


if __name__ == "__main__":
    unittest.main()
