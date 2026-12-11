import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from build_episode_from_prompt import deduplicate_stories
from src.aibrief.crew.text_utils import same_story_in_episode

# 11 Dec 2026: two outlets' takes on one event aired as stories 1 and 10.
INSTINCT_AIM = {
    "headline": "Blocked on WhatsApp, Instinct Looks to Other Platforms for Its AI Assistants",
    "sources": ["Analytics India Magazine"],
    "body": ("Instinct, the maker of an AI personal assistant, is moving onto other messaging services after "
             "Meta limited how outside AI assistants can operate on WhatsApp, Analytics India Magazine reports. "
             "Founder Noah Shinn said the restrictions take effect on December 14. He said the assistant would "
             "stay on WhatsApp in Europe, Brazil and Turkey. Elsewhere users can reach it through Signal, "
             "Telegram, Rich Communication Services, known as RCS, and Instinct's own mobile apps."),
}
INSTINCT_TC = {
    "headline": "AI agent Instinct rolls out its own app ahead of WhatsApp removal",
    "sources": ["TechCrunch"],
    "body": ("Meta-owned WhatsApp is tightening its rules again, TechCrunch reports. Noah Shinn, chief executive "
             "of the AI startup Instinct, said the agent will be pulled from WhatsApp on December 14. Exceptions "
             "include Europe, Brazil and Turkey. Instinct went live this week in the U.S. on RCS, short for "
             "Rich Communication Services, and has released an Android app."),
}
INSTINCT_GOOGLE = {
    "headline": "Instinct brings its AI agent to Google Messages with RCS support",
    "sources": ["TechCrunch"],
    "body": ("Instinct is bringing its AI agent to Google Messages, with support for RCS, TechCrunch reports. "
             "The agent was already available via Apple's iMessage, WhatsApp, SMS, Telegram and email. Through "
             "a partnership with Google, it now reaches Android's built-in messaging app too."),
}
FTC = {
    "headline": "FTC subpoenas OpenAI and Anthropic over safety incidents",
    "sources": ["Reuters"],
    "body": ("The Federal Trade Commission has sent subpoenas to OpenAI and Anthropic seeking records on safety "
             "incidents, Reuters reports. The agency wants documents covering internal reviews."),
}
SIMONS = {
    "headline": "Simons, OpenAI and Anthropic put 15 million dollars behind maths and AI",
    "sources": ["Reuters"],
    "body": ("The Simons Foundation, OpenAI and Anthropic are funding a programme on mathematics and AI, "
             "Reuters reports. Grants will go to university groups in the United States and Europe."),
}


class SameStoryInEpisodeTests(unittest.TestCase):
    def test_two_outlets_on_one_event(self):
        self.assertTrue(same_story_in_episode(INSTINCT_AIM, INSTINCT_TC))
        self.assertTrue(same_story_in_episode(INSTINCT_TC, INSTINCT_AIM))

    def test_same_company_different_news(self):
        self.assertFalse(same_story_in_episode(INSTINCT_TC, INSTINCT_GOOGLE))
        self.assertFalse(same_story_in_episode(INSTINCT_AIM, INSTINCT_GOOGLE))

    def test_two_shared_names_are_not_enough(self):
        self.assertFalse(same_story_in_episode(FTC, SIMONS))

    def test_builder_keeps_the_first_of_the_pair(self):
        kept = deduplicate_stories([dict(INSTINCT_AIM), dict(FTC), dict(INSTINCT_TC), dict(INSTINCT_GOOGLE)])
        self.assertEqual([s["headline"] for s in kept],
                         [INSTINCT_AIM["headline"], FTC["headline"], INSTINCT_GOOGLE["headline"]])


if __name__ == "__main__":
    unittest.main()
