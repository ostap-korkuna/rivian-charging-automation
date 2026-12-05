# Automation settings: mode and night charging limit

import json
import os
import threading
from enum import Enum


class AutomationMode(Enum):
    OFF = 0  # charging automation off
    DEFAULT = 1  # using excess solar during the day, charging at full speed at night (up to a limit)
    SOLAR_ONLY = 2  # only using excess solar, not charging at night


class HubitatSettings:
    """Hubitat virtual devices are the source of truth; UI changes are pushed to them."""
    source = 'hubitat'

    def __init__(self, hubitat):
        self.hubitat = hubitat

    def get_mode(self):
        if not self.hubitat.is_automation_on():
            return AutomationMode.OFF
        return AutomationMode.DEFAULT if self.hubitat.is_night_charging_on() else AutomationMode.SOLAR_ONLY

    def get_night_limit(self):
        return self.hubitat.get_night_charging_limit()

    def update(self, mode=None, night_limit=None):
        if night_limit is not None:
            night_on = self.hubitat.is_night_charging_on()
            # setLevel on a virtual dimmer also turns it on, so restore the switch afterwards
            self.hubitat.set_night_charging_limit(night_limit)
            if mode in (None, AutomationMode.OFF):
                self.hubitat.set_night_charging_on(night_on)
        if mode == AutomationMode.OFF:
            self.hubitat.set_automation_on(False)
        elif mode is not None:
            self.hubitat.set_automation_on(True)
            self.hubitat.set_night_charging_on(mode == AutomationMode.DEFAULT)


class LocalSettings:
    """Settings stored in a local JSON file (used when Hubitat is not configured)."""
    source = 'local'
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
        'source': settings.source,
    }
