"""Verify 9:16 layouts preserve all corners and do not bake in the horizontal footer."""
from pathlib import Path
import os
import sys
import unittest

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(os.getenv("SKILL_DIR", ROOT / "skills" / "football-tactics-video"))
sys.path.insert(0, str(SKILL / "scripts"))

from fonts import font_file
from overlay import footer_height
from portrait import portrait, _typeset


class PortraitTests(unittest.TestCase):
    def test_all_corners_and_no_footer(self):
        for w, h, double in [(720, 1280, False), (1080, 1920, True)]:
            field = Image.new("RGB", (w, round(w*9/16)), "#125C38")
            draw = ImageDraw.Draw(field)
            for i, x in enumerate([0, w-10]):
                for j, y in enumerate([0, field.height-10]):
                    draw.rectangle((x, y, x+9, y+9), (40+i*70, 15, 45+j*60))
            frame = Image.new("RGB", (w, field.height + footer_height(w, double)), "magenta")
            frame.paste(field)
            scene = {"minute": "18′", "title": "两翼换位", "_two_lines": double,
                     "captions": [[0, "回撤接球"], [1, "补位"]]}
            result = portrait(frame, scene, .5, .5, "战术分析", h, font_file())
            self.assertEqual(result.size, (w, h))
            self.assertEqual(result.mode, "RGB")
            top = next(y for y in range(h) if result.getpixel((0, y)) == (40, 15, 45))
            crop = result.crop((0, top, w, top + field.height))
            self.assertEqual(crop.tobytes(), field.tobytes())
            self.assertNotIn(bytes((255, 0, 255))*32, result.tobytes())

    def test_wrapped_text(self):
        caption = "前锋在中卫上抢前就已经加速，先把中卫引向边路。第一脚送到防线身后，随后斜传给中路跟进的队友。"
        rows, face = _typeset(caption, font_file(), 626, 43)
        self.assertEqual(len(rows), 3)
        self.assertEqual("".join(rows), caption)
        self.assertTrue(all(face.getlength(r) <= 626 for r in rows))
        rows, _ = _typeset("第一脚\n第二脚", font_file(), 626, 43)
        self.assertEqual(rows, ["第一脚", "第二脚"])


if __name__ == "__main__":
    unittest.main()
