import logging
import math
from datetime import datetime
from AutomationState import now_iso
from Config import Config
from EnphaseAPI import EnphaseAPI
from RivianAPI import RivianAPI
from Settings import AutomationMode

logger = logging.getLogger(__name__)


def apply_dashboard_overrides(config, settings):
    # Values saved from the dashboard win over the config file: they
    # are the owner's most recent word, and the config object is built
    # fresh each cycle, so writing them onto it here is the whole
    # mechanism. Only the manual night hours can be overridden this
    # way; everything else comes from the config file alone.
    start = settings.get_night_start()
    end = settings.get_night_end()
    if start is not None and end is not None:
        config.night_time_start = start
        config.night_time_end = end


def is_night_time(config, now=None):
    # "Night" is the off-peak window: the hours when grid electricity
    # is cheapest, which is when grid charging is allowed. It is a
    # plain clock window, from night-time-start to night-time-end, so
    # those hours are the values to change to match a utility's
    # off-peak period. The window wraps past midnight: the morning
    # side (before the end hour) is still the night that opened the
    # evening before.
    now = now or datetime.now().astimezone()
    if now.tzinfo is None:
        # A naive "now" is read as local wall-clock time, so callers
        # (and tests) can pass datetime.now() without a timezone.
        now = now.astimezone()
    end = now.replace(hour=config.night_time_end % 24, minute=0,
                      second=0, microsecond=0)
    if now < end:
        return True
    # Evening side: at or after the start hour. A start of 24 (the
    # shipped default, midnight) has no evening side; the window
    # opens when the date rolls over.
    return (config.night_time_start != 24
            and now >= now.replace(hour=config.night_time_start % 24,
                                   minute=0, second=0, microsecond=0))


def night_window(config, now=None):
    # The current night window as the dashboard states it, computed
    # from the same hours is_night_time charges by, for example
    # "Night: 00:00 to 07:00" for the shipped defaults.
    return {'opens': '{:02d}:00'.format(config.night_time_start % 24),
            'closes': '{:02d}:00'.format(config.night_time_end % 24)}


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
            return
    except Exception as e:
        logger.warning('Could not load vehicle image: %s', e)
    # Fallback order for the dashboard picture (the first three steps are
    # handled inside get_vehicle_image_url): a vehicle-image-url set in
    # the config, then the R2 visualizer address built from the config's
    # build codes, then the mobile image service, then this bundled
    # file. The bundled file exists because the image service serves no
    # R2 renders (verified 2026-12-12: it returns only the R1T). To swap
    # the picture, replace web/static/vehicle-fallback.png and clear image_url in
    # data/state.json so this runs again.
    state.set_image_url('/static/vehicle-fallback.png')


def run_charging_automation(settings, state):
    logger.info('Running charging automation cycle...')

    def report(msg, amps, grid=None):
        state.update(message=msg, amps=amps, grid_w=None if grid is None else round(grid))

    mode = settings.get_mode()
    state.update(mode=mode.name)

    logger.info('Automation mode: {}'.format(mode))

    # Check automation is ON
    if mode == AutomationMode.OFF:
        logger.info('Automation is OFF')
        state.update(message='Automation is off')
        return

    config = Config('config.json')
    apply_dashboard_overrides(config, settings)
    state.update(night_window=night_window(config))
    rivian = RivianAPI(config, 'rivian-session.json')
    state.update(
        plugged_in=rivian.is_charger_connected(),
        charging=rivian.is_charging(),
        battery_level=rivian.get_battery_level(),
        vehicle_charge_limit=rivian.get_battery_limit(),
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
