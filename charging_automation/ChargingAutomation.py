import logging
import math
from datetime import datetime
from AutomationState import now_iso
from Config import Config
from EnphaseAPI import EnphaseAPI
from RivianAPI import RivianAPI
from Settings import AutomationMode

logger = logging.getLogger(__name__)


def is_night_time(config):
    current_hour = datetime.now().hour
    return current_hour < config.night_time_end or current_hour >= config.night_time_start


def calculate_delta_amp(grid_consumption):
    # Amp = Watt / 240
    # round up to 2Amp — charger minimal step
    # If grid consumption is positive we want to round up and decrease more to avoid consuming at all.
    # If consumption is negative we also round up a negative number to make a smaller absolute increase in Amps.

    delta_amp = -math.ceil(grid_consumption / 240 / 2) * 2
    return delta_amp


def is_delta_amp_too_small(delta_amp):
    return -3 < delta_amp < 3


def update_vehicle_image(rivian, state):
    if state.image_url:
        return
    try:
        url = rivian.get_vehicle_image_url()
        if url:
            state.set_image_url(url)
    except Exception as e:
        logger.warning('Could not load vehicle image: %s', e)


def run_charging_automation(hubitat, settings, state):
    logger.info('Running charging automation cycle...')

    def report(msg, amps, grid=None):
        state.update(message=msg, amps=amps, grid_w=None if grid is None else round(grid))
        if hubitat:
            hubitat.set_info_message(msg, amps, grid or 0)

    logger.info('Reading settings ({})...'.format(settings.source))
    mode = settings.get_mode()
    state.update(mode=mode.name)

    logger.info('Automation mode: {}'.format(mode))

    # Check automation is ON
    if mode == AutomationMode.OFF:
        logger.info('Automation is OFF')
        state.update(message='Automation is off')
        return

    config = Config('config.json')
    rivian = RivianAPI(config, 'rivian-session.json')
    state.update(
        plugged_in=rivian.is_charger_connected(),
        charging=rivian.is_charging(),
        battery_level=rivian.get_battery_level(),
        vehicle_updated_at=now_iso())
    update_vehicle_image(rivian, state)
    enphase = EnphaseAPI('config.json')

    # Check if charger is plugged in
    if not rivian.is_charger_connected():
        logger.info('Charger not plugged in')
        rivian.set_schedule_off()
        report('Charging: not plugged in', 0)
        return

    # Current charging speed
    current_amp = rivian.get_current_schedule_amp() if rivian.is_charging() else 0

    # Check night time
    if is_night_time(config):
        if mode == AutomationMode.SOLAR_ONLY:
            logger.info('Mode == Solar-only: Disabling charging at night')
            rivian.set_schedule_off()
            current_amp = 0
            report('Charging: disabled (night off)', 0)
        if mode == AutomationMode.DEFAULT:
            # In default mode, charge to a certain % at night
            charging_limit = settings.get_night_limit()
            ev_battery_level = rivian.get_battery_level()
            if ev_battery_level < charging_limit:
                logger.info('Mode == Default: Charging to {}% at night (now at {}%)'.format(
                    charging_limit, round(ev_battery_level)))
                rivian.set_schedule_default()
                report('Charging: enabled (night)', RivianAPI.AMPS_MAX)
                # Short-circuit if already charging
                return
            else:
                logger.info('Mode == Default: Charged to {}% at night (already at {}%)'.format(
                    charging_limit, round(ev_battery_level)))
                rivian.set_schedule_off()
                current_amp = 0
                report('Charging: disabled (night full)', 0)

    # Read production data from Enphase
    grid_consumption = enphase.get_median_grid_consumption()
    state.update(solar=enphase.last_live_stats, solar_updated_at=now_iso())
    delta_amp = calculate_delta_amp(grid_consumption)
    logger.info('Grid consumption: {} ; Current Amp: {} ; Delta Amp: {}'.format(grid_consumption, current_amp, delta_amp))

    if is_delta_amp_too_small(delta_amp):
        # Ignore small changes to avoid flipping
        logger.info('Small or no change. Ignoring')
        # Always set the expected state
        rivian.set_schedule_amps(current_amp)
        report('Charging: disabled' if current_amp == 0 else 'Charging: enabled', current_amp, grid_consumption)
        return

    new_amp = current_amp + delta_amp
    if new_amp > RivianAPI.AMPS_MAX:
        new_amp = RivianAPI.AMPS_MAX
    if new_amp < RivianAPI.AMPS_MIN:
        new_amp = 0

    logger.info('Current Amp: {} ; New Amp: {}'.format(current_amp, new_amp))
    if new_amp == 0:
        rivian.set_schedule_off()
        report('Charging: disabled', new_amp, grid_consumption)
    else:
        rivian.set_schedule_amps(new_amp)
        report('Charging: enabled', new_amp, grid_consumption)

    logger.info('Automation cycle complete')
