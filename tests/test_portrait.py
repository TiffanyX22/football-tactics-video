"""Verify 9:16 layouts preserve all corners and do not bake in the horizontal footer."""
from pathlib import Path
import os
import sys
import unittest

from PIL import Image, ImageChops, ImageDraw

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

    def test_action_crop_keeps_native_pixels_and_caption_margins(self):
        for w in (720, 1080):
            h = w*16//9
            for height in (w, w*5//4):
                with self.subTest(width=w, height=height):
                    # Alternating scanlines expose any resizing of player labels.
                    field = Image.new("RGB", (w, height), "#327352")
                    ink = ImageDraw.Draw(field)
                    for y in range(0, height, 2):
                        ink.line((1, y, w-1, y), fill="#225A43")
                    frame = Image.new("RGB", (w, height+footer_height(w, True)), "magenta")
                    frame.paste(field)
                    scene = {"_action_crop": True, "_two_lines": True}
                    plain = portrait(frame, scene, 0, .2, "", h, font_file())
                    top = next(y for y in range(h) if plain.getpixel((0, y)) == (50, 115, 82))
                    bottom = top + height
                    self.assertEqual(plain.crop((0, top, w, bottom)).tobytes(), field.tobytes())
                    self.assertNotIn(bytes((255, 0, 255))*32, plain.tobytes())
                    scene.update(title="直塞破门", minute="78′",
                                 captions=[[0, "后卫还在回头。\n前锋已经启动。\n传球正好送到脚下。"]])
                    marked = portrait(frame, scene, 0, .2, "训练示范", h, font_file())
                    changed = ImageChops.difference(plain, marked)
                    self.assertIsNone(changed.crop((0, top, w, bottom)).getbbox())
                    header = changed.crop((0, 0, w, top)).getbbox()
                    captions = changed.crop((0, bottom, w, h)).getbbox()
                    self.assertGreater(header[1], w*.01)
                    self.assertLess(header[3], top-w*.01)
                    self.assertGreater(captions[1], w*.02)
                    self.assertLess(captions[3], h-bottom-w*.075)


if __name__ == "__main__":
    unittest.main()
