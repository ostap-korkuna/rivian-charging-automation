# Shared state between the automation loop and the web UI

import json
import logging
import os
import threading
from collections import deque
from datetime import datetime

logger = logging.getLogger(__name__)

# Two days of cycles at the 10-minute cadence, so the dashboard's
# Markdown export covers a full weekend instead of the last few hours.
# CHANGE-ME: raise or lower to taste; the page groups by date either way.
HISTORY_SIZE = 288
HISTORY_FIELDS = ('mode', 'message', 'amps', 'grid_w', 'battery_level', 'error')


def now_iso():
    return datetime.now().astimezone().isoformat(timespec='seconds')


class AutomationState:
    def __init__(self, state_file):
        self._state_file = state_file
        self._lock = threading.Lock()
        self._run_requested = threading.Event()
        self._history = deque(maxlen=HISTORY_SIZE)
        self._status = {
            'running': False,
            'last_run_started': None,
            'last_run_finished': None,
            'next_run_at': None,
            'error': None,
            'mode': None,
            'message': None,
            'amps': None,
            'grid_w': None,
            'plugged_in': None,
            'charging': None,
            'battery_level': None,
            'vehicle_charge_limit': None,
            'vehicle_updated_at': None,
            'solar': None,
            'solar_updated_at': None,
            'image_url': None,
            'night_window': None,
        }
        self._load()

    def _load(self):
        if not os.path.exists(self._state_file):
            return
        try:
            with open(self._state_file) as f:
                data = json.load(f)
            self._history.extend(data.get('history', []))
            self._status['image_url'] = data.get('image_url')
        except (OSError, ValueError) as e:
            logger.warning('Could not load saved state: %s', e)

    def _save(self):
        tmp_file = self._state_file + '.tmp'
        try:
            with open(tmp_file, 'w') as f:
                json.dump({'image_url': self._status['image_url'], 'history': list(self._history)}, f)
            os.replace(tmp_file, self._state_file)
        except OSError as e:
            logger.warning('Could not save state: %s', e)

    @property
    def image_url(self):
        with self._lock:
            return self._status['image_url']

    def set_image_url(self, url):
        with self._lock:
            self._status['image_url'] = url
            self._save()

    def update(self, **fields):
        with self._lock:
            self._status.update(fields)

    def start_cycle(self):
        with self._lock:
            self._status.update(running=True, last_run_started=now_iso(),
                                message=None, amps=None, grid_w=None, solar=None, error=None)

    def finish_cycle(self, error, next_run_at):
        with self._lock:
            status = self._status
            status.update(running=False, last_run_finished=now_iso(),
                          next_run_at=next_run_at.astimezone().isoformat(timespec='seconds'),
                          error=error)
            entry = {'time': status['last_run_finished']}
            entry.update({field: status[field] for field in HISTORY_FIELDS})
            self._history.append(entry)
            self._save()

    def snapshot(self):
        with self._lock:
            return {'status': dict(self._status), 'history': list(reversed(self._history))}

    def request_run(self):
        self._run_requested.set()

    def wait_for_run_request(self, timeout):
        requested = self._run_requested.wait(timeout)
        self._run_requested.clear()
        return requested
