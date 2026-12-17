import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from download_daily_editorial_visuals import STORY_MANIFEST, download_daily_visuals, stills_match_episode


class StillsMatchTest(unittest.TestCase):
    def folder(self, headlines, stories_on_disk):
        d = tempfile.mkdtemp()
        for i in range(1, stories_on_disk + 1):
            for c in (1, 2, 3):
                open(os.path.join(d, f"s{i}_cut{c}.jpg"), "wb").close()
        if headlines is not None:
            with open(os.path.join(d, STORY_MANIFEST), "w", encoding="utf-8") as f:
                json.dump(headlines, f)
        return d

    def test_same_stories_reuse_stills(self):
        heads = ["A", "B"]
        self.assertTrue(stills_match_episode(self.folder(heads, 2), heads))

    def test_different_story_list_downloads_again(self):
        self.assertFalse(stills_match_episode(self.folder(["A", "B"], 2), ["C", "B"]))

    def test_old_folder_without_manifest_downloads_again(self):
        self.assertFalse(stills_match_episode(self.folder(None, 9), ["A"] * 9))

    def test_missing_cuts_for_longer_episode(self):
        heads = ["A"] * 15
        self.assertFalse(stills_match_episode(self.folder(heads, 9), heads))


    def test_recent_hero_is_skipped_and_fallback_provenance_is_saved(self):
        from src.aibrief.entity_visual_resolver import FALLBACK_IMAGES

        date = "2026-12-17"
        recent = "https://example.org/recent.jpg"
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch("download_daily_editorial_visuals.VisualMemoryManager") as manager, \
             mock.patch("download_daily_editorial_visuals.requests.get") as http, \
             mock.patch("src.aibrief.entity_visual_resolver.resolve_hero_candidates",
                        return_value=[(recent, "Recent"), (FALLBACK_IMAGES[0], "Approved fallback")]):
            original = Path.cwd()
            try:
                os.chdir(tmp)
                active = Path("src/aibrief/data/active_episode.json")
                active.parent.mkdir(parents=True)
                active.write_text(json.dumps({"date": date, "stories": [{"headline": "Story"}]}), encoding="utf-8")
                fallback = Path("public", FALLBACK_IMAGES[0])
                fallback.parent.mkdir(parents=True)
                fallback.write_bytes(b"approved fallback asset")
                memory = manager.return_value
                memory.data = {"history": [{"date": "2026-12-16", "assets": [{"url": recent}]}]}

                download_daily_visuals(date)

                output = Path("public/aibrief/assets/editorial", date, "s1_cut1.jpg")
                self.assertEqual(output.read_bytes(), fallback.read_bytes())
                self.assertEqual(memory.register_episode_visuals.call_args.args[1][0]["url"], FALLBACK_IMAGES[0])
                http.assert_not_called()
            finally:
                os.chdir(original)


if __name__ == "__main__":
    unittest.main()
