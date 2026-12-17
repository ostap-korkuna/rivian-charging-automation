# Tests for the night window: the fixed clock window defined by
# night-time-start / night-time-end, which is the off-peak window
# (the hours when grid electricity is cheapest).
#
# Run from the repo root:  python3 -m unittest discover -s tests
#
# ChargingAutomation imports the Enphase wrapper, which needs the
# enphase_api library from the app's environment. The night math never
# touches it, so the wrapper is stubbed out before the import.

import os
import sys
import types
import unittest
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..',
                                'charging_automation'))

if 'EnphaseAPI' not in sys.modules:
    stub = types.ModuleType('EnphaseAPI')
    stub.EnphaseAPI = object
    sys.modules['EnphaseAPI'] = stub

from ChargingAutomation import is_night_time, night_window


def config(start, end):
    return types.SimpleNamespace(night_time_start=start,
                                 night_time_end=end)


class NightWindowTest(unittest.TestCase):
    def test_window_wraps_past_midnight(self):
        cfg = config(19, 7)
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 20, 0)))
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 6, 30)))
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 14, 12, 0)))
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 14, 7, 30)))

    def test_window_edges_are_on_the_hour(self):
        cfg = config(19, 7)
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 14, 18, 59)))
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 19, 0)))
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 6, 59)))
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 14, 7, 0)))

    def test_midnight_start_has_no_evening_side(self):
        # The shipped defaults: start 24, end 7, so the window is
        # 00:00 to 07:00 and the evening before midnight is still day.
        cfg = config(24, 7)
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 13, 23, 0)))
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 0, 30)))
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 6, 59)))
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 14, 7, 0)))

    def test_off_peak_style_window(self):
        # A typical utility off-peak period, 23:00 to 06:00.
        cfg = config(23, 6)
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 14, 22, 0)))
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 23, 30)))
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 5, 0)))
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 14, 6, 0)))
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 14, 12, 0)))

    def test_naive_and_aware_now_agree(self):
        cfg = config(24, 7)
        naive = datetime(2026, 12, 14, 6, 30)
        self.assertEqual(is_night_time(cfg, naive),
                         is_night_time(cfg, naive.astimezone()))


class NightWindowTextTest(unittest.TestCase):
    # The dashboard states the window with these values, so they are
    # pinned to the same hours the automation charges by.

    def test_shipped_defaults_state_midnight_to_0700(self):
        win = night_window(config(24, 7), datetime(2026, 12, 14, 12, 0))
        self.assertEqual(win, {'opens': '00:00', 'closes': '07:00'})

    def test_evening_start_is_stated_as_its_hour(self):
        win = night_window(config(19, 7), datetime(2026, 12, 14, 12, 0))
        self.assertEqual(win, {'opens': '19:00', 'closes': '07:00'})


if __name__ == '__main__':
    unittest.main()
