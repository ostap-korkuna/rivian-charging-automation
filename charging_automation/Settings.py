# Automation settings: mode, night charging limit, and the values the
# dashboard can set for the day/night window (location, manual hours)

import json
import os
import threading
from enum import Enum


class AutomationMode(Enum):
    OFF = 0  # charging automation off
    DEFAULT = 1  # using excess solar during the day, charging at full speed at night (up to a limit)
    SOLAR_ONLY = 2  # only using excess solar, not charging at night


# Marks "argument not given" in Settings.update, so an explicit None
# can mean "clear this value" for the optional fields below.
_UNSET = object()


class Settings:
    """Settings stored in a local JSON file, editable from the web UI or by hand."""
    DEFAULTS = {
        'mode': AutomationMode.SOLAR_ONLY.name,
        'night_limit': 50,
        # Optional dashboard-set values; None means "not set here, the
        # config file decides". A set location makes the night window
        # sun-driven; manual hours apply when no location is in effect.
        'latitude': None,
        'longitude': None,
        'night_start': None,
        'night_end': None,
    }

    def __init__(self, settings_file):
        self.settings_file = settings_file
        self._lock = threading.Lock()

    def _load(self):
        data = dict(self.DEFAULTS)
        if os.path.exists(self.settings_file):
            with open(self.settings_file) as f:
                data.update(json.load(f))
        return data

    def get_mode(self):
        with self._lock:
            return AutomationMode[self._load()['mode']]

    def get_night_limit(self):
        with self._lock:
            return self._load()['night_limit']

    def get_latitude(self):
        with self._lock:
            return self._load()['latitude']

    def get_longitude(self):
        with self._lock:
            return self._load()['longitude']

    def get_night_start(self):
        with self._lock:
            return self._load()['night_start']

    def get_night_end(self):
        with self._lock:
            return self._load()['night_end']

    def update(self, mode=None, night_limit=None, latitude=_UNSET,
               longitude=_UNSET, night_start=_UNSET, night_end=_UNSET):
        with self._lock:
            data = self._load()
            if mode is not None:
                data['mode'] = mode.name
            if night_limit is not None:
                data['night_limit'] = night_limit
            # The optional fields use the _UNSET sentinel: passing a
            # value sets it, passing None clears it, and not passing
            # it leaves the stored value alone.
            for key, value in (('latitude', latitude),
                               ('longitude', longitude),
                               ('night_start', night_start),
                               ('night_end', night_end)):
                if value is not _UNSET:
                    data[key] = value
            tmp_file = self.settings_file + '.tmp'
            with open(tmp_file, 'w') as f:
                json.dump(data, f, indent=4)
            os.replace(tmp_file, self.settings_file)


def read_settings(settings):
    return {
        'mode': settings.get_mode().name,
        'night_limit': settings.get_night_limit(),
        'latitude': settings.get_latitude(),
        'longitude': settings.get_longitude(),
        'night_start': settings.get_night_start(),
        'night_end': settings.get_night_end(),
    }
