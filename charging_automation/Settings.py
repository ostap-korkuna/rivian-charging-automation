# Automation settings: mode and night charging limit

import json
import os
import threading
from enum import Enum


class AutomationMode(Enum):
    OFF = 0  # charging automation off
    DEFAULT = 1  # using excess solar during the day, charging at full speed at night (up to a limit)
    SOLAR_ONLY = 2  # only using excess solar, not charging at night


class Settings:
    """Settings stored in a local JSON file, editable from the web UI or by hand."""
    DEFAULTS = {'mode': AutomationMode.SOLAR_ONLY.name, 'night_limit': 50}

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

    def update(self, mode=None, night_limit=None):
        with self._lock:
            data = self._load()
            if mode is not None:
                data['mode'] = mode.name
            if night_limit is not None:
                data['night_limit'] = night_limit
            tmp_file = self.settings_file + '.tmp'
            with open(tmp_file, 'w') as f:
                json.dump(data, f, indent=4)
            os.replace(tmp_file, self.settings_file)


def read_settings(settings):
    return {
        'mode': settings.get_mode().name,
        'night_limit': settings.get_night_limit(),
    }
