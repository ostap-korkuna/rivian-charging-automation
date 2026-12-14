import logging
import math
from datetime import datetime, timedelta, timezone
from AutomationState import now_iso
from Config import Config
from EnphaseAPI import EnphaseAPI
from RivianAPI import RivianAPI
from Settings import AutomationMode

logger = logging.getLogger(__name__)


def _sun_time(latitude, longitude, day, rising):
    # Sunrise or sunset for a place and date, as an aware local
    # datetime, from the standard NOAA solar approximation (accurate
    # to a few minutes, no external service and no extra dependency).
    # The two events share one calculation; they differ only in the
    # approximate-time anchor (06:00 rising, 18:00 setting) and in
    # which side of the hour angle is taken. Returns None when the
    # event does not happen that day (polar day or polar night), so
    # callers can fall back to a fixed clock window.
    zenith = math.radians(90.833)  # official sunrise/sunset zenith
    lat = math.radians(latitude)
    lng_hour = longitude / 15.0
    # Approximate time of the event, in days from the start of the year.
    anchor = 6 if rising else 18
    t = day.timetuple().tm_yday + (anchor - lng_hour) / 24.0
    # Sun's mean anomaly, then its true longitude.
    mean_anomaly = 0.9856 * t - 3.289
    longitude_sun = (mean_anomaly
                     + 1.916 * math.sin(math.radians(mean_anomaly))
                     + 0.020 * math.sin(math.radians(2 * mean_anomaly))
                     + 282.634) % 360
    # Right ascension, adjusted into the same quadrant as the longitude.
    right_ascension = math.degrees(
        math.atan(0.91764 * math.tan(math.radians(longitude_sun)))) % 360
    right_ascension += (math.floor(longitude_sun / 90) * 90
                        - math.floor(right_ascension / 90) * 90)
    right_ascension /= 15.0
    # Solar declination, then the local hour angle of the event.
    sin_dec = 0.39782 * math.sin(math.radians(longitude_sun))
    cos_dec = math.cos(math.asin(sin_dec))
    cos_h = ((math.cos(zenith) - sin_dec * math.sin(lat))
             / (cos_dec * math.cos(lat)))
    if cos_h > 1 or cos_h < -1:
        return None
    hour_angle = math.degrees(math.acos(cos_h)) / 15.0
    if rising:
        hour_angle = 24.0 - hour_angle
    # Mean time of the event, converted to UTC hours, then to local
    # time.
    mean_time = hour_angle + right_ascension - 0.06571 * t - 6.622
    utc_dt = (datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
              + timedelta(hours=mean_time - lng_hour))
    local = utc_dt.astimezone()
    # The approximation anchors on the anchor day's sun position, but
    # the event's UTC instant can fall on a neighboring date: a sunset
    # at a western longitude happens after midnight UTC, so the raw
    # result can carry yesterday's date. The time of day is the
    # accurate part (neighboring days differ by about a minute), so
    # pull the date onto the day asked about; callers compare the
    # result against that day's clock.
    while local.date() < day:
        local += timedelta(days=1)
    while local.date() > day:
        local -= timedelta(days=1)
    return local


def sunrise_time(latitude, longitude, day):
    return _sun_time(latitude, longitude, day, rising=True)


def sunset_time(latitude, longitude, day):
    return _sun_time(latitude, longitude, day, rising=False)


def _coordinates(config):
    latitude = getattr(config, 'latitude', None)
    longitude = getattr(config, 'longitude', None)
    if latitude is None or longitude is None:
        return None
    return latitude, longitude


def apply_dashboard_overrides(config, settings):
    # Values saved from the dashboard win over the config file: they
    # are the owner's most recent word, and the config object is built
    # fresh each cycle, so writing them onto it here is the whole
    # mechanism. A location (the page's "Use my location" button, or
    # coordinates typed into the settings file) makes the window
    # sun-driven; the page's manual hours apply only when no location
    # is in effect, which is_night_time already enforces by
    # preferring coordinates.
    latitude = settings.get_latitude()
    longitude = settings.get_longitude()
    if latitude is not None and longitude is not None:
        config.latitude = latitude
        config.longitude = longitude
    start = settings.get_night_start()
    end = settings.get_night_end()
    if start is not None and end is not None:
        config.night_time_start = start
        config.night_time_end = end


def is_night_time(config, now=None):
    # What "night" means, resolved in this order:
    # 1. When latitude and longitude are configured, night is the
    #    sun's own window: it opens at local sunset and closes at
    #    local sunrise, and the configured clock hours are ignored.
    #    The morning side needs no date bookkeeping: before today's
    #    sunrise it is still the night that opened yesterday.
    # 2. With no coordinates (or on a polar day or night, when one of
    #    the sun events does not happen), the fixed night-time-start /
    #    night-time-end window applies. The shipped defaults (start
    #    19, end 7) describe a day of 07:00 to 19:00, a rounded
    #    average day for the USA as a whole.
    now = now or datetime.now().astimezone()
    if now.tzinfo is None:
        # A naive "now" is read as local wall-clock time, so callers
        # (and tests) can pass datetime.now() without a timezone and
        # still compare cleanly against the aware sun times below.
        now = now.astimezone()
    coords = _coordinates(config)
    if coords is not None:
        sunset = sunset_time(coords[0], coords[1], now.date())
        sunrise = sunrise_time(coords[0], coords[1], now.date())
        if sunset is not None and sunrise is not None:
            return now >= sunset or now < sunrise
    end = now.replace(hour=config.night_time_end % 24, minute=0,
                      second=0, microsecond=0)
    if now < end:
        return True
    # Evening side: at or after the start hour. A start of 24 (midnight)
    # has no evening side; the window opens when the date rolls over.
    return (config.night_time_start != 24
            and now >= now.replace(hour=config.night_time_start % 24,
                                   minute=0, second=0, microsecond=0))


def night_window(config, now=None):
    # The current night window as the dashboard states it, computed
    # from the same rules is_night_time charges by. With coordinates
    # the window is stated in sun events: the sunset that opens (or
    # opened) it and the sunrise that closes (or will close) it,
    # chosen around "now" so the line describes the night in progress
    # or the one coming next, for example "Night: sunset (17:35) to
    # sunrise (07:32)". Without coordinates the configured clock
    # hours are stated as-is.
    now = now or datetime.now().astimezone()
    if now.tzinfo is None:
        now = now.astimezone()
    coords = _coordinates(config)
    if coords is not None:
        today = now.date()
        sunrise = sunrise_time(coords[0], coords[1], today)
        if sunrise is not None and now < sunrise:
            # Morning side: this night opened at yesterday's sunset
            # and closes at this morning's sunrise.
            sunset = sunset_time(coords[0], coords[1],
                                 today - timedelta(days=1))
            closes = sunrise
        else:
            sunset = sunset_time(coords[0], coords[1], today)
            closes = sunrise_time(coords[0], coords[1],
                                  today + timedelta(days=1))
        if sunset is not None and closes is not None:
            return {'opens': sunset.strftime('%H:%M'),
                    'closes': closes.strftime('%H:%M'),
                    'opens_at_sunset': True, 'closes_at_sunrise': True}
    return {'opens': '{:02d}:00'.format(config.night_time_start % 24),
            'closes': '{:02d}:00'.format(config.night_time_end % 24),
            'opens_at_sunset': False, 'closes_at_sunrise': False}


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
