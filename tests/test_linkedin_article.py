import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.aibrief.generate_linkedin_article import build_linkedin_article, clean_summary

EPISODE = {
    "date": "2026-10-13",
    "stories": [
        {"region": "USA", "headline": "Intel, Broadcom CEOs warn capital crunch",
         "script": "In another major development, the CEOs of Intel and Broadcom warned about capital.",
         "whyThisMatters": "The CEOs of Intel and Broadcom warned about capital.",
         "source": "CNBC", "sourceUrl": "https://www.cnbc.com/x"},
        {"region": "INDIA", "headline": "How AI exposure varies across Indian states",
         "script": "Turning to India, Kerala leads.", "whyThisMatters": "",
         "source": "Mint", "sourceUrl": "https://www.livemint.com/y"},
    ],
}


class LinkedInArticleTest(unittest.TestCase):
    def build(self):
        with tempfile.TemporaryDirectory() as d:
            ep = os.path.join(d, "ep.json")
            with open(ep, "w", encoding="utf-8") as f:
                json.dump(EPISODE, f)
            text = build_linkedin_article(ep, output_article_path=os.path.join(d, "a.md"),
                                          output_post_path=os.path.join(d, "p.txt"))
            self.assertTrue(os.path.exists(os.path.join(d, "linkedin_article_2026-10-13.md")))
            return text

    def test_weekly_round_up_says_these_are_stories_not_in_the_daily_episodes(self):
        with tempfile.TemporaryDirectory() as d:
            text = build_linkedin_article(episode=dict(EPISODE, date="2026-10-18", weekly=True),
                                          output_article_path=os.path.join(d, "a.md"),
                                          output_post_path=os.path.join(d, "p.txt"), video_url="https://youtu.be/x")
        self.assertIn("Weekly AI Round-up — Sunday, 18 October 2026 (IST)", text)
        self.assertIn("Important AI stories from 12 October to 17 October 2026 that did not make the daily episodes", text)
        self.assertIn("This week's round-up brings 2 AI stories", text)
        self.assertIn("Leading the week:", text)
        self.assertIn("Watch this week's round-up: https://youtu.be/x", text)
        self.assertIn("This week at a glance", text)
        self.assertNotIn("Today", text.split("Subscribe")[0])

    def test_weekly_narration_matches(self):
        from build_episode_from_prompt import parse_markdown_prompt
        md = ("# SanMitra AI News Wire\n\n## Weekly Round-up — Sunday, 18 October 2026 (IST)\n\n# USA\n\n"
              "### ASML warns it cannot meet AI chip demand\nSource: Reuters\n"
              "https://www.reuters.com/technology/asml-warns-ai-chip-demand-2026-10-15/\n\n"
              + EPISODE["stories"][0]["script"] * 3 + "\n")
        ep = parse_markdown_prompt(md)
        self.assertTrue(ep["intro"]["script"].startswith("This week in AI, the stories you may have missed: ASML"))
        self.assertIn("did not make our daily briefs", ep["intro"]["script"])
        self.assertTrue(ep["outro"]["script"].startswith("Those were the week's important developments"))

    def test_header_dates(self):
        text = self.build()
        self.assertIn("AI Brief — Tuesday, 13 October 2026 (IST)", text)
        self.assertIn("Covering Monday, 12 October 2026", text)

    def test_only_mentions_stories_in_the_brief(self):
        text = self.build()
        for invented in ("GPT-6.1", "World Labs", "Singapore", "Open Agent Safety Platform", "2023 and 2024"):
            self.assertNotIn(invented, text)
        self.assertIn("2 AI stories from 2 news outlets", text)
        self.assertIn("🔹 USA: Intel, Broadcom CEOs warn capital crunch.", text)

    def test_summary_not_repeated_and_lead_in_removed(self):
        text = self.build()
        self.assertEqual(text.count("warned about capital"), 1)
        self.assertNotIn("In another major development", text)
        self.assertIn("Kerala leads.", text)

    def test_video_link_under_opening_and_channel_at_end(self):
        with tempfile.TemporaryDirectory() as d:
            text = build_linkedin_article(episode=EPISODE, video_url="https://youtu.be/abc123",
                                          output_article_path=os.path.join(d, "a.md"),
                                          output_post_path=os.path.join(d, "p.txt"))
        lines = [l for l in text.splitlines() if l.strip()]
        self.assertEqual(lines[4], "▶️ Watch today's video brief: https://youtu.be/abc123")
        self.assertIn("youtube.com/@SanMitraTechSolutions", lines[-2])

    def test_without_a_video_the_article_does_not_promise_one(self):
        with tempfile.TemporaryDirectory() as d:
            paths = dict(output_article_path=os.path.join(d, "a.md"), output_post_path=os.path.join(d, "p.txt"))
            daily = build_linkedin_article(episode=EPISODE, **paths)
            weekly = build_linkedin_article(episode=dict(EPISODE, date="2026-10-18", weekly=True), **paths)
        for text in (daily, weekly):
            self.assertNotIn("9:30 PM", text)
            self.assertNotIn("youtube.com", text)
            self.assertIn("Follow us here on LinkedIn", text)
        self.assertIn("that did not make the daily briefs", weekly)

    def test_article_only_run_records_stories_without_making_a_video(self):
        from unittest import mock
        import run_autonomous_brief as rab
        # A failed write keeps the plain article and does not stop the run.
        for record, write in ((True, [[]]), (False, RuntimeError("signed out"))):
            cwd = os.getcwd()
            with tempfile.TemporaryDirectory() as d:
                os.chdir(d)
                try:
                    os.makedirs(os.path.join("out", "aibrief"))
                    open(os.path.join("out", "aibrief", "linkedin_article_2026-10-13.md"), "w").close()
                    os.makedirs(os.path.join("src", "aibrief", "data"))
                    with open(os.path.join("src", "aibrief", "data", "active_episode.json"), "w") as f:
                        json.dump(EPISODE, f)
                    with mock.patch("src.aibrief.crew.run_autonomous_crew", return_value=EPISODE) as crew, \
                            mock.patch.object(rab, "run_step") as step, \
                            mock.patch.object(rab.subprocess, "run") as sub, \
                            mock.patch.dict(os.environ, {"GDRIVE_FOLDER_ID": ""}), \
                            mock.patch("src.aibrief.write_linkedin_article.write_article", side_effect=write) as writer, \
                            mock.patch("src.aibrief.write_linkedin_cover.write_cover", side_effect=RuntimeError("no browser")) as cover, \
                            mock.patch("src.aibrief.crew.crew_orchestrator.save_aired_episode") as save, \
                            mock.patch("src.aibrief.crew.crew_orchestrator.record_aired_stories") as ledger:
                        rab.run_pipeline("2026-10-13", article_only=True, upload_youtube=record)
                finally:
                    os.chdir(cwd)
            self.assertFalse(crew.call_args.kwargs["visuals"])
            writer.assert_called_once()
            # No cover for a plain article, and a failed cover does not stop the run.
            self.assertEqual(cover.call_count, 1 if record else 0)
            step.assert_not_called()
            sub.assert_not_called()
            self.assertEqual(save.called, record)
            self.assertEqual(ledger.called, record)

    def test_crew_writer_has_no_fixed_paragraphs(self):
        from src.aibrief.crew.linkedin_publisher import LinkedInPublisher
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            try:
                path = LinkedInPublisher(EPISODE).generate_article_text()
                text = open(path, encoding="utf-8").read()
            finally:
                os.chdir(cwd)
        self.assertNotIn("recalibration", text)
        self.assertNotIn("STRATEGIC TAKEAWAY", text)
        self.assertIn("Intel, Broadcom CEOs warn capital crunch", text)

    def test_clean_summary(self):
        self.assertEqual(clean_summary("Expanding on regulatory scrutiny, nuvacore is raising."), "Nuvacore is raising.")
        self.assertEqual(clean_summary("Also today. Nuvacore is raising."), "Nuvacore is raising.")
        self.assertEqual(clean_summary("In China. China Mobile tripled capacity."), "China Mobile tripled capacity.")


if __name__ == "__main__":
    unittest.main()
