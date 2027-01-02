import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.aibrief.write_linkedin_cover import _label, article_sections, find_browser, take_picture, to_page, write_cover

MD = """# 🌐 Daily AI News Brief — Saturday, 2 January 2027

## 🌍 WORLD

### 1. Robot dog

It was tried in 12 homes.

## 🇮🇳 INDIA

### 2. Complaints

Faff filed 200 complaints.

## 🔭 THE BIG PICTURE

Close.
"""


def cover(**changes):
    panel = lambda s, t, h: {"section": s, "left": "robot", "right": "bank", "points": [{"text": t, "highlight": h}]}
    return {"yellow": "People still", "white": "set the standard", "subjects": ["Care Robots,", "Civic Agents"],
            "panels": [panel("WORLD", "Robot dog tried in 12 homes.", "12 homes"), panel("INDIA", "Faff filed 200 complaints.", "200")],
            "glance": [{"icon": "robot", "lines": ["Care", "Robots"]}] * 5} | changes


def claude(*drafts):
    return mock.Mock(side_effect=[SimpleNamespace(stderr="", stdout=json.dumps(
        {"is_error": False, "structured_output": d})) for d in drafts])


class CoverTest(unittest.TestCase):
    def make(self, run, fits=("ok",), md=MD):
        def picture(page, png, answers=iter(fits)):
            open(png, "wb").close()
            return next(answers)
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            with open(os.path.join(d, "linkedin_article_2027-01-02.md"), "w", encoding="utf-8") as f:
                f.write(md)
            page = os.path.join(d, "linkedin_article_2027-01-02.html")
            with open(page, "w", encoding="utf-8") as f:
                f.write('<div class="bar"></div><h1 id="title">T</h1>')
            try:
                notes = write_cover("2027-01-02", d, run=run, picture=picture)
            finally:
                self.saved = os.path.exists(os.path.join(d, "linkedin_cover_2027-01-02.png"))
                with open(page, encoding="utf-8") as f:
                    self.page = f.read()
            return notes

    def test_cover_is_saved_and_shown_on_the_copy_page(self):
        self.assertEqual(self.make(claude(cover())), [])
        self.assertTrue(self.saved)
        self.assertLess(self.page.index('src="linkedin_cover_2027-01-02.png"'), self.page.index('<h1 id="title">'))

    def test_wrong_figure_or_long_text_is_sent_back(self):
        bad = cover()
        bad["panels"][1]["points"] = [{"text": "Faff filed 900 complaints.", "highlight": "900"}]
        run = claude(bad, cover())
        self.make(run)
        self.assertIn("900", run.call_args.kwargs["input"])
        run = claude(cover(), cover())
        self.make(run, fits=("too long: Robot dog", "ok"))
        self.assertIn("too long: Robot dog", run.call_args.kwargs["input"])

    def test_no_cover_rather_than_a_wrong_one(self):
        with self.assertRaises(RuntimeError):
            self.make(claude(cover(), cover()), fits=("too long: x", "too long: x"))
        self.assertFalse(self.saved)
        self.assertNotIn("linkedin_cover", self.page)

    def test_research_moves_to_the_strip_when_all_regions_have_news(self):
        md = "".join(f"## {h}\n\n### 1. T\n\nText.\n\n" for h in
                     ("🌍 WORLD", "🇺🇸 USA", "🇨🇳 CHINA", "🌏 ASIA", "🇮🇳 INDIA", "🔬 RESEARCH DESK", "🎯 KEY TAKEAWAYS"))
        self.assertEqual(list(article_sections(md))[-1], "RESEARCH")
        run = claude(cover(), cover())
        with self.assertRaises(RuntimeError):
            self.make(run, md=md)
        self.assertIn("WORLD, USA, CHINA, ASIA, INDIA. The research paper has no panel.", run.call_args_list[0].kwargs["input"])

    def test_labels(self):
        self.assertEqual(_label("2027-01-02", False), "DAILY AI NEWS BRIEF | 2 JAN 2027")
        self.assertEqual(_label("2026-12-27", True), "WEEKLY AI ROUND-UP | 21 – 26 DEC 2026")
        self.assertEqual(_label("2027-01-03", True), "WEEKLY AI ROUND-UP | 28 DEC 2026 – 2 JAN 2027")

    def test_words_cannot_add_html(self):
        page = to_page(cover(yellow="<script>x</script>"), "2027-01-02")
        self.assertNotIn("<SCRIPT>X", page)
        self.assertNotIn("{{", page)

    def test_real_browser_measures_the_text(self):
        try:
            find_browser()
        except RuntimeError as e:
            self.skipTest(str(e))
        with tempfile.TemporaryDirectory() as d:
            png = os.path.join(d, "c.png")
            self.assertEqual(take_picture(to_page(cover(), "2027-01-02"), png), "ok")
            with open(png, "rb") as f:
                head = f.read(24)
            self.assertEqual((int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")), (1920, 1080))
            self.assertIn("too long", take_picture(to_page(cover(white="w" * 90), "2027-01-02"), png))


if __name__ == "__main__":
    unittest.main()
