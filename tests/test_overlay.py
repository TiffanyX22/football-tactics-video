"""Regression tests for moving labels, captions, scoreboards and foot rings."""
import os
from pathlib import Path
import sys
import unittest

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(os.getenv("SKILL_DIR", ROOT / "skills" / "football-tactics-video"))
sys.path.insert(0, str(SKILL / "scripts"))
import overlay
from render import font_file


class OverlayTests(unittest.TestCase):
    def test_only_scoreboard_protected(self):
        im = Image.new("RGB", (640, 360), "#228448")
        players = [({}, (300, 280), overlay.MINT)]
        baseline = im.getpixel((16, 16))
        overlay._spotlights(im, players, 1, [0, 0, .2, .09])
        self.assertEqual(im.getpixel((16, 16)), baseline)
        self.assertNotEqual(im.getpixel((400, 16)), baseline)
        self.assertEqual(im.getpixel((400, 16)), im.getpixel((400, 48)))
        self.assertGreater(im.getpixel((132, 16))[1], im.getpixel((160, 16))[1])

    def test_foot_mask_and_non_grass_fallback(self):
        im = Image.new("RGB", (640, 360), "#167A4B")
        ImageDraw.Draw(im).rectangle((317, 160, 323, 180), fill="#FAFAFE")
        frame = im.copy()
        overlay._marker(frame, (320, 180), overlay.MINT, turf=im)
        self.assertEqual(im.crop((317, 160, 324, 181)).tobytes(),
                         frame.crop((317, 160, 324, 181)).tobytes())
        self.assertNotEqual(im.tobytes(), frame.tobytes())
        plain = Image.new("RGB", im.size, "#3F4142")
        result = plain.copy()
        overlay._marker(result, (320, 180), overlay.MINT, turf=plain)
        self.assertNotEqual(result.tobytes(), plain.tobytes())

    def test_crossing_does_not_flip_labels(self):
        image = Image.new("RGB", (1280, 720))
        state, offsets = {}, []
        font = font_file(os.getenv("CJK_FONT"))
        for i in range(51):
            d = (i - 25) * 7
            players = [({"_name": "a", "label": "前锋"}, (640+d, 360), overlay.MINT),
                       ({"_name": "b", "label": "中卫"}, (640-d, 360), overlay.AMBER)]
            overlay._labels(image, players, font, state, i/25)
            offsets.append(state["b"][2:])
            if i == 25:
                self.assertGreater(abs(state["a"][3] - state["b"][3]), 39)
        # Exclude player translation. Bound additional motion to 12 px per frame.
        deltas = np.diff(offsets, axis=0)
        self.assertLessEqual(np.linalg.norm(deltas, axis=1).max(), 12.01)

    def test_caption_wrap_and_manual_break(self):
        font = font_file(os.getenv("CJK_FONT"))
        copy = "前锋在中卫上抢前已经开始斜插，传球时中场正好转过身来。第一脚送到防线身后，第二脚斜传到远角。"
        scene = {"minute": "11′", "title": "右路直塞", "captions": [[0, copy]]}
        self.assertTrue(overlay.needs_two_lines(scene, 1280, font))
        limit = 1280 - overlay._tags(scene, 1280, font)[1] - 25
        rows, face = overlay._caption_rows(copy, font, 1280, limit, True)
        self.assertEqual(len(rows), 2)
        self.assertEqual("".join(rows), copy)
        self.assertGreaterEqual(face.size, 24)
        self.assertTrue(all(face.getlength(r) <= limit for r in rows))
        rows, _ = overlay._caption_rows("直塞\n射门", font, 1280, limit, True)
        self.assertEqual(rows, ("直塞", "射门"))
        self.assertEqual(overlay.footer_height(1280), 86)
        self.assertEqual(overlay.footer_height(1280, True), 126)

    def test_callback_and_dashed_arrows(self):
        seen = []
        scene = {
            "tracks": {"p": {"kind": "player", "points": [[0, .25, .5], [1, .75, .5]]}},
            "_decorate": lambda im, pos, at, source, font: seen.append(pos["p"]),
            "arrows": [{"kind": kind, "from": [.1, y], "to": [.9, y], "start": 0,
                        "end": 1} for kind, y in [("risk", .25), ("option", .75)]],
        }
        im = Image.new("RGB", (640, 360), "#26704A")
        result = np.asarray(overlay.draw_frame(im, scene, .75, .5, .5, None))
        self.assertEqual(seen, [(320, 180)])
        for y in [90, 270]:
            stripe = result[y, 70:180].max(axis=1) > 170
            self.assertGreater(np.count_nonzero(stripe[1:] ^ stripe[:-1]), 6)


if __name__ == "__main__":
    unittest.main()
