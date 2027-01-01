import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.aibrief.crew.news_harvester import main_article_text
from src.aibrief.write_linkedin_article import to_html, write_article

EPISODE = {"date": "2027-01-02", "stories": [
    {"region": "WORLD", "headline": "A paper on memory", "script": "From the research desk.", "source": "arXiv",
     "sourceUrl": "https://arxiv.org/abs/1", "researchDesk": "Research Watch"},
    {"region": "INDIA", "headline": "Infosys trains 500 staff", "script": "Infosys trains 500 staff.",
     "source": "Mint", "sourceUrl": "https://is.gd/b"},
    {"region": "USA", "headline": "Bank limits agents", "script": "A bank limits agents.",
     "source": "CNBC", "sourceUrl": "https://is.gd/a"},
]}
PAGE = {"text": "The page says 500 people were trained. " * 20}


def draft(**changes):
    story = lambda n: {"number": n, "title": f"Title {'abc'[n - 1]}", "body": ["What happened."], "findings": [], "why": "Ask who checks."}
    return {"theme": "Theme", "intro": ["One.", "Two."], "stories": [story(1), story(2), story(3)],
            "big_picture": {"heading": "Heading", "points": [{"lead": "Lead.", "text": "Text."}], "close": "Close."},
            "takeaways": [{"label": "Ask:", "text": "Ask now."}], "closing": ["Maker and checker."],
            "hashtags": ["AIAgents", "#ai"]} | changes


def claude(*drafts):
    return mock.Mock(side_effect=[SimpleNamespace(stderr="", stdout=json.dumps(
        {"is_error": False, "structured_output": d})) for d in drafts])


class WriteArticleTest(unittest.TestCase):
    def write(self, run, fetch=lambda u: PAGE, ep=EPISODE, **kw):
        with tempfile.TemporaryDirectory() as d:
            notes = write_article(ep, d, fetch=fetch, run=run, **kw)
            self.assertTrue(os.path.exists(os.path.join(d, f"linkedin_article_{ep['date']}.html")))
            with open(os.path.join(d, f"linkedin_article_{ep['date']}.md"), encoding="utf-8") as f:
                return notes, f.read()

    def test_published_layout(self):
        run = claude(draft())
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test"}):
            notes, md = self.write(run)
        self.assertEqual(notes, [])
        self.assertNotIn("ANTHROPIC_API_KEY", run.call_args.kwargs["env"])
        self.assertTrue(md.startswith("# 🌐 Daily AI News Brief — Saturday, 2 January 2027\n"))
        order = ["Reporting window: Friday, 1 January 2027 to Saturday, 2 January 2027", "## 🇺🇸 USA", "### 1. Title a",
                 "🔗 Source: CNBC https://is.gd/a", "## 🇮🇳 INDIA", "### 2.", "## 🔬 RESEARCH DESK", "### 3.",
                 "Research status", "🔗 Research Paper: arXiv https://arxiv.org/abs/1", "THE BIG PICTURE",
                 "KEY TAKEAWAYS FOR BUSINESS LEADERS", "1. **Ask:** Ask now.", "Closing Perspective", "Subscribe",
                 "**Disclaimer:**", "#AI #ArtificialIntelligence #AINews #AIAgents #SanMitraAINewsWire"]
        places = [md.index(x) for x in order]
        self.assertEqual(places, sorted(places))
        self.assertEqual(md.count("**Why it matters:**"), 3)
        self.assertNotIn("WORLD\n", md)
        self.assertNotIn("Watch today", md)  # no video is made

    def test_weekly_header_and_video_line(self):
        _, md = self.write(claude(draft()), ep=dict(EPISODE, date="2027-01-03", weekly=True), video_url="https://youtu.be/x")
        self.assertIn("Weekly AI Round-up — Sunday, 3 January 2027", md)
        self.assertIn("Reporting period: Monday, 28 December 2026 to Saturday, 2 January 2027", md)
        self.assertEqual(md.count("Watch this week's round-up: https://youtu.be/x"), 2)

    def test_invented_figure_is_sent_back_then_reported(self):
        bad = draft(closing=["It grew 37% last year."])
        run = claude(bad, draft())
        self.assertEqual(self.write(run)[0], [])
        self.assertIn("37", run.call_args.kwargs["input"])
        notes, _ = self.write(claude(bad, bad))
        self.assertIn("Check before posting", notes[0])

    def test_incomplete_article_is_refused(self):
        bad = draft(stories=draft()["stories"][:2])
        with self.assertRaises(RuntimeError):
            self.write(claude(bad, bad))

    def test_unreadable_page_is_reported(self):
        notes, _ = self.write(claude(draft()), fetch=lambda u: {} if "is.gd/a" in u else PAGE)
        self.assertEqual(len(notes), 1)
        self.assertIn("Bank limits agents", notes[0])

    def test_api_key_is_the_fallback(self):
        api = mock.Mock(return_value=draft())
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test"}):
            notes, _ = self.write(mock.Mock(side_effect=FileNotFoundError("claude")), api=api)
        self.assertIn("API key", notes[0])
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(FileNotFoundError):
            self.write(mock.Mock(side_effect=FileNotFoundError("claude")), api=api)

    def test_written_text_cannot_add_links_or_html(self):
        _, md = self.write(claude(draft(closing=["<script>x</script> See https://evil.example now."])))
        self.assertNotIn("evil.example", md)
        self.assertNotIn("<script>", md)
        page = to_html(md)
        self.assertIn('<a href="https://is.gd/a">', page)
        self.assertIn("<strong>Why it matters:</strong>", page)


class MainArticleTest(unittest.TestCase):
    P = ["This is paragraph number %s of the real article, long enough to count as proper body text." % w
         for w in ("one", "two", "three", "four")]

    def test_lists_of_other_headlines_are_replaced_by_the_article(self):
        teaser = "<article><p>Another headline that has nothing to do with this story, but runs on for quite a while.</p></article>"
        page = f"<main><article>{''.join(f'<p>{p}</p>' for p in self.P)}{teaser}</article>{teaser * 3}</main>"
        self.assertEqual(main_article_text(page, "AI\n- Other headline\n- Another"), "\n".join(self.P))

    def test_a_good_extraction_is_kept(self):
        page = f"<article>{''.join(f'<p>{p}</p>' for p in self.P)}</article>"
        self.assertEqual(main_article_text(page, "\n".join(self.P)), "\n".join(self.P))
        self.assertEqual(main_article_text("<div><p>x</p></div>", "text"), "text")


if __name__ == "__main__":
    unittest.main()
