# Tests for the dashboard-set day/night basis: the settings file's
# location and manual hours, and how they override the config file
# for one cycle.
#
# Run from the repo root:  python3 -m unittest discover -s tests
#
# ChargingAutomation imports the Enphase wrapper, which needs the
# enphase_api library from the app's environment. The override logic
# never touches it, so the wrapper is stubbed out before the import.

import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..',
                                'charging_automation'))

if 'EnphaseAPI' not in sys.modules:
    stub = types.ModuleType('EnphaseAPI')
    stub.EnphaseAPI = object
    sys.modules['EnphaseAPI'] = stub

from ChargingAutomation import apply_dashboard_overrides
from Settings import Settings, read_settings


class FakeConfig:
    def __init__(self):
        self.latitude = 1.0
        self.longitude = 2.0
        self.night_time_start = 19
        self.night_time_end = 7


class SettingsBasisTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = Settings(os.path.join(self.tmp.name, 'settings.json'))

    def test_defaults_are_unset(self):
        self.assertIsNone(self.settings.get_latitude())
        self.assertIsNone(self.settings.get_longitude())
        self.assertIsNone(self.settings.get_night_start())
        self.assertIsNone(self.settings.get_night_end())

    def test_round_trip_and_read_settings(self):
        self.settings.update(latitude=30.2672, longitude=-97.7431,
                             night_start=20, night_end=6)
        data = read_settings(self.settings)
        self.assertEqual(data['latitude'], 30.2672)
        self.assertEqual(data['longitude'], -97.7431)
        self.assertEqual(data['night_start'], 20)
        self.assertEqual(data['night_end'], 6)

    def test_clearing_one_pair_leaves_the_other(self):
        self.settings.update(latitude=30.2672, longitude=-97.7431,
                             night_start=20, night_end=6)
        self.settings.update(latitude=None, longitude=None)
        self.assertIsNone(self.settings.get_latitude())
        self.assertEqual(self.settings.get_night_start(), 20)

    def test_unrelated_update_preserves_the_basis(self):
        self.settings.update(latitude=30.2672, longitude=-97.7431)
        self.settings.update(night_limit=80)
        self.assertEqual(self.settings.get_latitude(), 30.2672)
        self.assertEqual(self.settings.get_night_limit(), 80)


class OverrideTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = Settings(os.path.join(self.tmp.name, 'settings.json'))

    def test_nothing_set_leaves_the_config_alone(self):
        config = FakeConfig()
        apply_dashboard_overrides(config, self.settings)
        self.assertEqual((config.latitude, config.longitude), (1.0, 2.0))
        self.assertEqual((config.night_time_start, config.night_time_end), (19, 7))

    def test_location_wins_over_the_config(self):
        self.settings.update(latitude=30.2672, longitude=-97.7431)
        config = FakeConfig()
        apply_dashboard_overrides(config, self.settings)
        self.assertEqual((config.latitude, config.longitude), (30.2672, -97.7431))

    def test_partial_location_is_ignored(self):
        # The web API enforces pairs, but a hand-edited settings file
        # must not half-apply either.
        self.settings.update(latitude=30.2672)
        config = FakeConfig()
        apply_dashboard_overrides(config, self.settings)
        self.assertEqual((config.latitude, config.longitude), (1.0, 2.0))

    def test_manual_hours_apply(self):
        self.settings.update(night_start=21, night_end=6)
        config = FakeConfig()
        apply_dashboard_overrides(config, self.settings)
        self.assertEqual((config.night_time_start, config.night_time_end), (21, 6))


if __name__ == '__main__':
    unittest.main()
