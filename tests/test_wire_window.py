import os
import sys
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.aibrief import breaking_wire
from src.aibrief.breaking_wire import IST


def _window_at(year, month, day, hour, minute=0):
    now = datetime(year, month, day, hour, minute, tzinfo=IST)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    with mock.patch.object(breaking_wire, "datetime", FrozenDatetime):
        return breaking_wire.window_start().astimezone(IST)


class WireWindowTests(unittest.TestCase):
    def test_seven_pm_run_starts_at_previous_episode(self):
        self.assertEqual(_window_at(2026, 12, 7, 19, 0), datetime(2026, 12, 6, 21, 30, tzinfo=IST))

    def test_late_evening_run_still_builds_today(self):
        # 7 Dec 2026: a 9:05 PM restart searched from 21:30 that same day and found nothing.
        self.assertEqual(_window_at(2026, 12, 7, 21, 5), datetime(2026, 12, 6, 21, 30, tzinfo=IST))
        self.assertEqual(_window_at(2026, 12, 7, 23, 50), datetime(2026, 12, 6, 21, 30, tzinfo=IST))

    def test_after_midnight_catch_up_builds_yesterday(self):
        self.assertEqual(_window_at(2026, 12, 8, 1, 30), datetime(2026, 12, 6, 21, 30, tzinfo=IST))

    def test_morning_run_builds_today(self):
        self.assertEqual(_window_at(2026, 12, 8, 6, 0), datetime(2026, 12, 7, 21, 30, tzinfo=IST))


if __name__ == "__main__":
    unittest.main()
