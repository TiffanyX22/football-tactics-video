"""Tests for the editorial rating inputs and 16:10 and 9:16 card layouts."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(os.getenv("SKILL_DIR", ROOT / "skills" / "football-tactics-video"))
sys.path.insert(0, str(SKILL / "scripts"))
from cards import FIELD, KEEPER, card_scenes, draw_card, player_score, validate_cards
from fonts import font_file


class CardTests(unittest.TestCase):
    def test_weighted_scores(self):
        values = dict.fromkeys(FIELD, 7)
        values["attack"] = 10
        for role, expected in [("forward", 8.1), ("midfield", 7.5), ("defender", 7.2)]:
            self.assertEqual(player_score({"position": role, "components": values}), expected)
        skills = dict.fromkeys(KEEPER, 8)
        skills["stopping"] = 10
        self.assertEqual(player_score({"position": "keeper", "components": skills}), 8.8)

    def test_incomplete_rating_rejected(self):
        for fields in [{"score": 11}, {"score": 1, "components": {}},
                       {"position": "keeper", "components": {"stopping": 9}}]:
            with self.assertRaises(ValueError):
                player_score(fields)
        for data in ({"intro": {"duration": .5}}, {"ratings": {"players": []}}):
            with self.assertRaises(ValueError):
                validate_cards(data)

    def test_chapters_and_formats(self):
        self.assertEqual(card_scenes({"fps": 25}), (None, None))
        font = font_file(os.getenv("CJK_FONT"))
        for count in range(1, 7):
            data = {"fps": 25, "intro": {"title": "右肋直塞", "subtitle": "前锋何时启动？"},
                    "ratings": {"duration": 4.8, "summary": "跑位先于传球", "players": [
                        {"name": "前锋", "badge": "MVP", "reason": "反跑后插上", "score": 8.5}
                    ] + [{"name": "中场", "reason": "向前传球", "score": 7.5}] * (count-1)}}
            validate_cards(data)
            intro, ratings = card_scenes(data)
            self.assertEqual([intro["_frames"], ratings["_frames"]], [50, 120])
            for size in [(640, 400), (480, 854)]:
                for scene in [intro, ratings]:
                    frame = draw_card(scene, *size, font, 1.0)
                    self.assertEqual(frame.mode, "RGB")
                    self.assertEqual(frame.size, size)
                    self.assertNotEqual(frame.tobytes(), draw_card(scene, *size, font, 0).tobytes())


if __name__ == "__main__":
    unittest.main()
