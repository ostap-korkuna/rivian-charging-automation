# Web UI and JSON API for monitoring and controlling the charging automation

import hmac
import logging
import os
import threading

from flask import Flask, Response, jsonify, request
from waitress import serve

from Settings import AutomationMode, read_settings

logger = logging.getLogger(__name__)


def create_app(settings, state, password=None):
    app = Flask(__name__, static_folder='static', static_url_path='/static')

    @app.before_request
    def check_request():
        if password:
            auth = request.authorization
            if not auth or not hmac.compare_digest((auth.password or '').encode(), password.encode()):
                return Response('Authentication required', 401,
                                {'WWW-Authenticate': 'Basic realm="Charging Automation"'})
        # Requiring a JSON body forces a CORS preflight, which blocks cross-site form posts
        if request.method == 'POST' and not request.is_json:
            return jsonify(error='Expected application/json'), 415

    @app.after_request
    def security_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Content-Security-Policy'] = "default-src 'self'; img-src 'self' https: data:"
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get('/')
    def index():
        return app.send_static_file('index.html')

    @app.get('/api/status')
    def status():
        return jsonify(state.snapshot())

    @app.get('/api/settings')
    def get_settings():
        try:
            return jsonify(read_settings(settings))
        except Exception as e:
            logger.error('Failed to read settings: %s', e)
            return jsonify(error='Failed to read settings: {}'.format(e)), 500

    @app.post('/api/settings')
    def update_settings():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error='Invalid JSON body'), 400

        mode = body.get('mode')
        if mode is not None:
            if mode not in AutomationMode.__members__:
                return jsonify(error='Invalid mode'), 400
            mode = AutomationMode[mode]

        night_limit = body.get('night_limit')
        if night_limit is not None:
            if isinstance(night_limit, bool) or not isinstance(night_limit, int) or not 1 <= night_limit <= 100:
                return jsonify(error='night_limit must be an integer between 1 and 100'), 400

        # Dashboard-set location and manual window hours. Each pair is
        # all-or-nothing; an explicit null pair clears the saved value
        # and the config file takes over again.
        extra = {}
        if 'latitude' in body or 'longitude' in body:
            lat, lon = body.get('latitude'), body.get('longitude')
            if (lat is None) != (lon is None):
                return jsonify(error='latitude and longitude must be set together'), 400
            if lat is not None:
                for value, low, high, name in ((lat, -90, 90, 'latitude'),
                                               (lon, -180, 180, 'longitude')):
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                        return jsonify(error='{} must be a number between {} and {}'.format(name, low, high)), 400
            extra['latitude'] = lat
            extra['longitude'] = lon
        if 'night_start' in body or 'night_end' in body:
            start, end = body.get('night_start'), body.get('night_end')
            if (start is None) != (end is None):
                return jsonify(error='night_start and night_end must be set together'), 400
            if start is not None:
                if isinstance(start, bool) or not isinstance(start, int) or not 12 <= start <= 24:
                    return jsonify(error='night_start must be an integer between 12 and 24'), 400
                if isinstance(end, bool) or not isinstance(end, int) or not 0 <= end <= 12:
                    return jsonify(error='night_end must be an integer between 0 and 12'), 400
            extra['night_start'] = start
            extra['night_end'] = end

        try:
            settings.update(mode=mode, night_limit=night_limit, **extra)
            logger.info('Settings updated from web UI: mode=%s night_limit=%s extra=%s',
                        mode, night_limit, sorted(extra))
            return jsonify(read_settings(settings))
        except Exception as e:
            logger.error('Failed to update settings: %s', e)
            return jsonify(error='Failed to update settings: {}'.format(e)), 500

    @app.post('/api/run')
    def run_now():
        state.request_run()
        return jsonify(ok=True), 202

    return app


def start_web_server(settings, state):
    port = int(os.environ.get('WEB_PORT', '8080'))
    password = os.environ.get('WEB_PASSWORD') or None
    app = create_app(settings, state, password)
    thread = threading.Thread(
        target=serve, args=(app,), kwargs={'host': '0.0.0.0', 'port': port, 'threads': 4},
        name='web-server', daemon=True)
    thread.start()
    logger.info('Web UI listening on port %s (password %s)', port, 'enabled' if password else 'disabled')
