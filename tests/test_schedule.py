import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from mint_dynamic_theme.schedule import seconds_until_next_change


class TestSecondsUntilNextChange(unittest.TestCase):
    def test_before_light_start(self):
        now = datetime(2026, 1, 1, 6, 0)
        schedule = {"light_start": "07:00", "dark_start": "19:00"}
        self.assertEqual(seconds_until_next_change(schedule, now=now), 3600.0)

    def test_between_boundaries(self):
        now = datetime(2026, 1, 1, 12, 0)
        schedule = {"light_start": "07:00", "dark_start": "19:00"}
        self.assertEqual(seconds_until_next_change(schedule, now=now), 7 * 3600.0)

    def test_after_dark_start(self):
        now = datetime(2026, 1, 1, 20, 0)
        schedule = {"light_start": "07:00", "dark_start": "19:00"}
        self.assertEqual(seconds_until_next_change(schedule, now=now), 11 * 3600.0)

    def test_wrapped_schedule(self):
        now = datetime(2026, 1, 1, 23, 0)
        schedule = {"light_start": "20:00", "dark_start": "06:00"}
        self.assertEqual(seconds_until_next_change(schedule, now=now), 7 * 3600.0)

    def test_exact_boundary_skips_to_the_next_one(self):
        now = datetime(2026, 1, 1, 7, 0)
        schedule = {"light_start": "07:00", "dark_start": "19:00"}
        self.assertEqual(seconds_until_next_change(schedule, now=now), 12 * 3600.0)

    def test_equal_boundaries_use_a_fallback(self):
        now = datetime(2026, 1, 1, 12, 0)
        schedule = {"light_start": "07:00", "dark_start": "07:00"}
        self.assertEqual(seconds_until_next_change(schedule, now=now), 3600.0)

    def test_invalid_schedule_falls_back_to_default(self):
        now = datetime(2026, 1, 1, 6, 0)
        schedule = {"light_start": "nope", "dark_start": "19:00"}
        self.assertEqual(seconds_until_next_change(schedule, now=now), 3600.0)


if __name__ == "__main__":
    unittest.main()
