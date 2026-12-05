import logging
import os
import sys
from datetime import datetime, timedelta
from AutomationState import AutomationState
from ChargingAutomation import run_charging_automation
from HubitatAPI import HubitatAPI
from Settings import HubitatSettings, LocalSettings

logger = logging.getLogger(__name__)

HUBITAT_CONFIG = 'hubitat-config.json'
DATA_DIR = os.environ.get('DATA_DIR', 'data')
WEB_UI_ENABLED = os.environ.get('WEB_UI_ENABLED', 'true').strip().lower() not in ('0', 'false', 'no', 'off')


def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s: %(message)s',
        stream=sys.stdout
    )


def main():
    setup_logging()

    iteration_time = 10 * 60

    os.makedirs(DATA_DIR, exist_ok=True)
    state = AutomationState(os.path.join(DATA_DIR, 'state.json'))

    if os.path.exists(HUBITAT_CONFIG):
        hubitat = HubitatAPI(HUBITAT_CONFIG)
        settings = HubitatSettings(hubitat)
    else:
        hubitat = None
        settings = LocalSettings(os.path.join(DATA_DIR, 'settings.json'))
    logger.info('Settings source: {}'.format(settings.source))

    if WEB_UI_ENABLED:
        # Imported lazily so Flask/waitress are only needed when the web UI is on
        from web.server import start_web_server
        start_web_server(settings, state)
    else:
        logger.info('Web UI disabled (WEB_UI_ENABLED=false)')

    logger.info('Charging Automation Started: run every {} seconds'.format(iteration_time))

    while True:
        state.start_cycle()
        error = None
        try:
            run_charging_automation(hubitat, settings, state)
        except Exception as e:
            logger.error("An error occurred: %s", e)
            error = str(e)
        state.finish_cycle(error, datetime.now() + timedelta(seconds=iteration_time))
        logger.info('Sleeping for {} seconds...'.format(iteration_time))
        if state.wait_for_run_request(iteration_time):
            logger.info('Run requested from web UI')


if __name__ == '__main__':
    main()
