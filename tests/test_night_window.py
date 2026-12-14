# Tests for the night window: the fixed-clock fallback, and the
# sun-driven window (sunset to sunrise) when coordinates are set.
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
from datetime import date, datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..',
                                'charging_automation'))

if 'EnphaseAPI' not in sys.modules:
    stub = types.ModuleType('EnphaseAPI')
    stub.EnphaseAPI = object
    sys.modules['EnphaseAPI'] = stub

from ChargingAutomation import (is_night_time, night_window,
                                sunrise_time, sunset_time)

# Austin, Texas: a real city location, used because its published
# sun times pin the approximation to reality.
AUSTIN = (30.2672, -97.7431)


def config(start, end, lat=None, lon=None):
    return types.SimpleNamespace(night_time_start=start,
                                 night_time_end=end,
                                 latitude=lat, longitude=lon)


class SunriseTest(unittest.TestCase):
    def test_austin_sunrise_matches_the_published_time(self):
        # Published sunrise for Austin on 2026-12-14 is 07:19 CST;
        # the NOAA approximation is expected within a few minutes.
        result = sunrise_time(*AUSTIN, date(2026, 12, 14))
        self.assertIsNotNone(result)
        minutes = result.hour * 60 + result.minute
        self.assertLessEqual(abs(minutes - (7 * 60 + 19)), 6)

    def test_polar_day_returns_none(self):
        # North pole in midsummer: the sun never sets, so there is no
        # sunrise to close the window with.
        self.assertIsNone(sunrise_time(90, 0, date(2026, 6, 21)))


class SunsetTest(unittest.TestCase):
    def test_austin_sunset_matches_the_published_time(self):
        # Published sunset for Austin on 2026-12-13 is 17:31 CST.
        result = sunset_time(*AUSTIN, date(2026, 12, 13))
        self.assertIsNotNone(result)
        self.assertEqual(result.date(), date(2026, 12, 13))
        minutes = result.hour * 60 + result.minute
        self.assertLessEqual(abs(minutes - (17 * 60 + 31)), 6)

    def test_solstice_sunset_stays_on_its_own_date(self):
        # A summer sunset at a western longitude lands after midnight
        # UTC; the local date must still be the date asked about.
        # Published for Austin on 2027-06-21: about 20:35 CDT.
        result = sunset_time(*AUSTIN, date(2027, 6, 21))
        self.assertIsNotNone(result)
        self.assertEqual(result.date(), date(2027, 6, 21))
        minutes = result.hour * 60 + result.minute
        self.assertLessEqual(abs(minutes - (20 * 60 + 35)), 6)


class NightWindowTest(unittest.TestCase):
    def test_sunrise_closes_the_window_when_coordinates_are_set(self):
        cfg = config(24, 7, *AUSTIN)
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 6, 30)))
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 14, 8, 0)))

    def test_sunset_opens_the_window_when_coordinates_are_set(self):
        # Sunset in Austin on 2026-12-13 is 17:31: before it is day,
        # after it is night, and the configured hours play no part.
        cfg = config(24, 7, *AUSTIN)
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 13, 12, 0)))
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 13, 17, 0)))
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 13, 18, 0)))
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 13, 23, 0)))

    def test_midnight_start_has_no_evening_side(self):
        cfg = config(24, 7)
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 13, 23, 0)))
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 0, 30)))

    def test_naive_and_aware_now_agree(self):
        cfg = config(24, 7, *AUSTIN)
        naive = datetime(2026, 12, 14, 6, 30)
        self.assertEqual(is_night_time(cfg, naive),
                         is_night_time(cfg, naive.astimezone()))

    def test_fixed_window_without_coordinates(self):
        cfg = config(24, 7)
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 6, 30)))
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 14, 7, 30)))

    def test_shipped_fallback_describes_a_0700_to_1900_day(self):
        cfg = config(19, 7)
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 20, 0)))
        self.assertTrue(is_night_time(cfg, datetime(2026, 12, 14, 6, 30)))
        self.assertFalse(is_night_time(cfg, datetime(2026, 12, 14, 12, 0)))


class NightWindowTextTest(unittest.TestCase):
    # The dashboard states the window with these values, so they are
    # pinned to the same rules the automation charges by.

    def test_coordinates_state_the_sun_window(self):
        # Asked on the morning side, the stated window is the night
        # in progress: opened at yesterday's sunset (17:31), closing
        # at this morning's sunrise (07:19).
        cfg = config(24, 7, *AUSTIN)
        win = night_window(cfg, datetime(2026, 12, 14, 6, 0))
        self.assertEqual(win['opens'], '17:31')
        self.assertEqual(win['closes'], '07:19')
        self.assertTrue(win['opens_at_sunset'])
        self.assertTrue(win['closes_at_sunrise'])

    def test_fixed_window_without_coordinates(self):
        win = night_window(config(19, 7), datetime(2026, 12, 14, 12, 0))
        self.assertEqual(win, {'opens': '19:00', 'closes': '07:00',
                               'opens_at_sunset': False,
                               'closes_at_sunrise': False})

    def test_polar_day_falls_back_to_the_fixed_close(self):
        cfg = config(24, 7, 90, 0)
        win = night_window(cfg, datetime(2026, 6, 21, 12, 0))
        self.assertEqual(win['closes'], '07:00')
        self.assertFalse(win['closes_at_sunrise'])


if __name__ == '__main__':
    unittest.main()
