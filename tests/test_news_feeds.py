"""Offline tests for the backup search links and the approved outlet list."""

import os
import sys
import unittest
from unittest import mock

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)
os.chdir(PROJECT_DIR)

import feedparser

from src.aibrief.crew.news_harvester import FEEDS, NewsHarvester, bing_news_url, publisher_url
from src.aibrief.source_authority import is_recognised_source

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>n</title>
<item><title>India launches a national AI compute programme</title>
<link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;url=https%3a%2f%2ftechnode.com%2f2026%2f12%2f28%2fstory%2f&amp;c=1</link>
<pubDate>Mon, 28 Dec 2026 04:00:00 GMT</pubDate><description>Summary</description></item>
<item><title>Paywalled story about AI models</title>
<link>http://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fwww.bloomberg.com%2fnews%2fx</link></item>
</channel></rss>"""


class SearchTest(unittest.TestCase):
    def test_publisher_url(self):
        self.assertEqual(publisher_url("http://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fa.com%2fb%3fc%3d1&x=2"),
                         "https://a.com/b?c=1")
        self.assertEqual(publisher_url("https://notbing.com/x?url=https://a.com"), "https://notbing.com/x?url=https://a.com")
        self.assertEqual(publisher_url("http://www.bing.com/news/apiclick.aspx?ref=x"), "")

    def test_query_is_encoded(self):
        self.assertIn("q=AI+%26+chips", bing_news_url("AI & chips"))

    def test_search_uses_article_links_and_skips_paywalls(self):
        parsed = feedparser.parse(RSS)
        with mock.patch("feedparser.parse", return_value=parsed):
            found = NewsHarvester("2026-12-28").search_recent_stories([("INDIA", "AI")])
        self.assertEqual([f["url"] for f in found], ["https://technode.com/2026/12/28/story/"])
        self.assertTrue(found[0]["published"].startswith("2026-12-28T04:00"))
        self.assertEqual(found[0]["region"], "INDIA")


class OutletTest(unittest.TestCase):
    def test_every_topup_feed_is_an_approved_outlet(self):
        """A feed the fact-checker rejects only wastes the top-up."""
        self.assertTrue(is_recognised_source("https://technode.com/2026/12/28/x/"))
        self.assertTrue(is_recognised_source("https://pandaily.com/x"))
        self.assertFalse(is_recognised_source("https://faketechnode.com/x"))
        for feed in FEEDS:
            host = feed["url"].replace("feeds.bbci.co.uk", "bbc.co.uk").replace("feeds.npr.org", "npr.org")
            self.assertTrue(is_recognised_source(host), feed["outlet"])


if __name__ == "__main__":
    unittest.main()
