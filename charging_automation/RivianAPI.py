# Rivian API wrapper

import logging
import os
import json
import requests
from datetime import datetime

logger = logging.getLogger(__name__)

# Rivian serves R2 renders from its "gold-iris" visualizer (the same
# system the rivian.com/r2 pages use). The address is a pure function of
# the build: trim slug, wheel code, paint code, and a frame number that
# picks the view angle in a 360-degree spin, so any R2 owner's picture
# can be constructed from their build codes with no per-car lookup.
# Verified frames: 00001 quarter front, 00018 pure side profile,
# 00037 quarter back. The older rivian.com/compimg pattern serves R1
# renders only; no R2 address exists there, which is why this exists.
R2_VISUALIZER_URL = ('https://media.rivian.com/image/upload/'
                     'dpr_auto/f_auto/q_auto:good,f_auto,c_lfill/v4/'
                     'gold-iris/visualizer/360/{trim}/{wheels}/{paint}/{frame}.png')
R2_VISUALIZER_DEFAULT_FRAME = '00018'  # pure side profile


def build_r2_visualizer_url(trim, wheels, paint, frame=None):
    # The frame may be written in the config as a string ("00018") or a
    # number (18); normalize it to the five digits the address uses.
    if frame is None or frame == '':
        frame = R2_VISUALIZER_DEFAULT_FRAME
    else:
        frame = '{:05d}'.format(int(frame))
    return R2_VISUALIZER_URL.format(trim=trim, wheels=wheels, paint=paint, frame=frame)


# The visualizer speaks in short codes; the configuration record Rivian
# keeps for the linked vehicle (loaded by init_user_info) speaks in
# option ids. The two vocabularies line up almost word for word:
#   paint   EXP-CBL  -> EXP-CBL       (used verbatim)
#   wheels  WHL-20AT -> 20AT          (the WHL- prefix is dropped)
#   trim    BLD-PRF2 -> performance   (mapped below; the option name is
#           the fallback for a trim the map does not know yet)
R2_TRIM_SLUGS = {
    'BLD-PRF2': 'performance',
}


def _trim_slug(option_id, option_name, model):
    if option_id in R2_TRIM_SLUGS:
        return R2_TRIM_SLUGS[option_id]
    # Fallback: slugify the option name, dropping the model token
    # ("R2 Performance" -> "performance"). A miss here is not fatal:
    # the caller falls through to the mobile image service, and the
    # config build codes override derivation entirely.
    words = (option_name or '').replace(model or '', ' ').split()
    slug = '-'.join(w.lower() for w in words if any(c.isalnum() for c in w))
    return slug or None


def derive_r2_visualizer_codes(model, configuration):
    # Turn the linked vehicle's own configuration record into the
    # (trim, wheels, paint) codes build_r2_visualizer_url expects, or
    # return None when the record cannot produce a complete address.
    # The visualizer serves R2 renders only, so other models get None
    # and keep using the mobile image service.
    if model != 'R2' or not configuration:
        return None
    trim = _trim_slug(configuration.get('trim_id'),
                      configuration.get('trim_name'), model)
    wheels = configuration.get('wheel_id') or ''
    if wheels.startswith('WHL-'):
        wheels = wheels[len('WHL-'):]
    paint = configuration.get('paint_id') or ''
    if not trim or not wheels or not paint:
        return None
    return trim, wheels, paint


class RivianAPI:
    GATEWAY_URL = 'https://rivian.com/api/gql/gateway/graphql'
    CHARGING_URL = 'https://rivian.com/api/gql/chrg/user/graphql'
    AMPS_MAX = 48
    AMPS_MIN = 8

    def __init__(self, config, session_file):
        self.config = config
        self.session_file = session_file
        self.app_session_token = None
        self.user_session_token = None
        self.csrf_token = None
        self.vehicle_id = None
        self.vehicle_model = None
        self.vehicle_configuration = None
        self.charging_status = None
        self.battery_level = None
        self.battery_limit = None
        self.login()
        self.init_vehicle_info()

    def init_session(self):
        # Getting CSRF token
        logger.info('Initializing new Rivian session...')
        request = {
            "operationName": "CreateCSRFToken",
            "variables": [],
            "query": "mutation CreateCSRFToken { createCsrfToken { __typename csrfToken appSessionToken } }"
        }
        headers = {'Content-Type': 'application/json'}
        response = requests.post(self.GATEWAY_URL, headers=headers, json=request)

        if response.status_code != 200:
            logger.error('Failed to make GraphQL request: {}'.format(response.text))
            return

        data = response.json()
        self.csrf_token = data['data']['createCsrfToken']['csrfToken']
        self.app_session_token = data['data']['createCsrfToken']['appSessionToken']

        username = self.config.rivian_user
        password = self.config.rivian_pass

        request = {
            "operationName": "Login",
            "variables": {
                "email": username,
                "password": password
            },
            "query": "mutation Login($email: String!, $password: String!) { login(email: $email, password: $password) { __typename ... on MobileLoginResponse { accessToken refreshToken userSessionToken } ... on MobileMFALoginResponse { otpToken } } }"
        }
        headers = {
            'a-sess': self.app_session_token,
            'csrf-token': self.csrf_token,
            'apollographql-client-name': 'com.rivian.android.consumer'
        }
        response = requests.post(self.GATEWAY_URL, headers=headers, json=request)

        if response.status_code != 200:
            logger.error('Failed to make GraphQL request: {}'.format(response.text))
            return

        data = response.json()
        self.user_session_token = data['data']['login']['userSessionToken']
        logger.info('Rivian session initialized')

    def init_user_info(self):
        if not self.app_session_token:
            return False

        logger.info('Loading Rivian user data...')
        request = {
            "operationName": "getUserInfo",
            "variables": {},
            "query": "query getUserInfo { currentUser { __typename id firstName lastName email address { __typename country } vehicles { __typename id name owner roles vin vas { __typename vasVehicleId vehiclePublicKey } vehicle { __typename model mobileConfiguration { __typename trimOption { __typename optionId optionName } exteriorColorOption { __typename optionId optionName } interiorColorOption { __typename optionId optionName } wheelOption { __typename optionId optionName } } vehicleState { __typename supportedFeatures { __typename name status } } otaEarlyAccessStatus } settings { __typename name { __typename value } } } enrolledPhones { __typename vas { __typename vasPhoneId publicKey } enrolled { __typename deviceType deviceName vehicleId identityId shortName } } pendingInvites { __typename id invitedByFirstName role status vehicleId vehicleModel email } } }"
        }

        headers = {
            'a-sess': self.app_session_token,
            'u-sess': self.user_session_token,
            'csrf-token': self.csrf_token,
            'apollographql-client-name': 'com.rivian.android.consumer'
        }

        response = requests.post(self.GATEWAY_URL, headers=headers, json=request)

        if response.status_code != 200:
            return False
        data = response.json()
        vehicle = data['data']['currentUser']['vehicles'][0]
        self.vehicle_id = vehicle['id']
        # Keep the linked vehicle's own build record alongside its id:
        # the dashboard picture is derived from it (see
        # derive_r2_visualizer_codes), so no owner has to hand-copy
        # build codes into the config file.
        vehicle_data = vehicle.get('vehicle') or {}
        self.vehicle_model = vehicle_data.get('model')
        mobile = vehicle_data.get('mobileConfiguration') or {}

        def option(key, field):
            return (mobile.get(key) or {}).get(field)

        self.vehicle_configuration = {
            'trim_id': option('trimOption', 'optionId'),
            'trim_name': option('trimOption', 'optionName'),
            'wheel_id': option('wheelOption', 'optionId'),
            'paint_id': option('exteriorColorOption', 'optionId'),
        }
        logger.info('Rivian user data loaded')
        return True

    def init_vehicle_info(self):
        logger.info('Loading Rivian vehicle data...')

        request = {
            "operationName": "GetVehicleState",
            "variables": {
                "vehicleID": self.vehicle_id
            },
            "query": "query GetVehicleState($vehicleID: String!) { vehicleState(id: $vehicleID) { __typename gnssLocation { __typename latitude longitude timeStamp } alarmSoundStatus { __typename timeStamp value } timeToEndOfCharge { __typename timeStamp value } doorFrontLeftLocked { __typename timeStamp value } doorFrontLeftClosed { __typename timeStamp value } doorFrontRightLocked { __typename timeStamp value } doorFrontRightClosed { __typename timeStamp value } doorRearLeftLocked { __typename timeStamp value } doorRearLeftClosed { __typename timeStamp value } doorRearRightLocked { __typename timeStamp value } doorRearRightClosed { __typename timeStamp value } windowFrontLeftClosed { __typename timeStamp value } windowFrontRightClosed { __typename timeStamp value } windowFrontLeftCalibrated { __typename timeStamp value } windowFrontRightCalibrated { __typename timeStamp value } windowRearLeftCalibrated { __typename timeStamp value } windowRearRightCalibrated { __typename timeStamp value } closureFrunkLocked { __typename timeStamp value } closureFrunkClosed { __typename timeStamp value } gearGuardLocked { __typename timeStamp value } closureLiftgateLocked { __typename timeStamp value } closureLiftgateClosed { __typename timeStamp value } windowRearLeftClosed { __typename timeStamp value } windowRearRightClosed { __typename timeStamp value } closureSideBinLeftLocked { __typename timeStamp value } closureSideBinLeftClosed { __typename timeStamp value } closureSideBinRightLocked { __typename timeStamp value } closureSideBinRightClosed { __typename timeStamp value } closureTailgateLocked { __typename timeStamp value } closureTailgateClosed { __typename timeStamp value } closureTonneauLocked { __typename timeStamp value } closureTonneauClosed { __typename timeStamp value } wiperFluidState { __typename timeStamp value } powerState { __typename timeStamp value } batteryHvThermalEventPropagation { __typename timeStamp value } vehicleMileage { __typename timeStamp value } brakeFluidLow { __typename timeStamp value } gearStatus { __typename timeStamp value } tirePressureStatusFrontLeft { __typename timeStamp value } tirePressureStatusValidFrontLeft { __typename timeStamp value } tirePressureStatusFrontRight { __typename timeStamp value } tirePressureStatusValidFrontRight { __typename timeStamp value } tirePressureStatusRearLeft { __typename timeStamp value } tirePressureStatusValidRearLeft { __typename timeStamp value } tirePressureStatusRearRight { __typename timeStamp value } tirePressureStatusValidRearRight { __typename timeStamp value } batteryLevel { __typename timeStamp value } chargerState { __typename timeStamp value } batteryLimit { __typename timeStamp value } remoteChargingAvailable { __typename timeStamp value } batteryHvThermalEvent { __typename timeStamp value } rangeThreshold { __typename timeStamp value } distanceToEmpty { __typename timeStamp value } otaAvailableVersionNumber { __typename timeStamp value } otaAvailableVersionWeek { __typename timeStamp value } otaAvailableVersionYear { __typename timeStamp value } otaCurrentVersionNumber { __typename timeStamp value } otaCurrentVersionWeek { __typename timeStamp value } otaCurrentVersionYear { __typename timeStamp value } otaDownloadProgress { __typename timeStamp value } otaInstallDuration { __typename timeStamp value } otaInstallProgress { __typename timeStamp value } otaInstallReady { __typename timeStamp value } otaInstallTime { __typename timeStamp value } otaInstallType { __typename timeStamp value } otaStatus { __typename timeStamp value } otaCurrentStatus { __typename timeStamp value } cabinClimateInteriorTemperature { __typename timeStamp value } cabinPreconditioningStatus { __typename timeStamp value } cabinPreconditioningType { __typename timeStamp value } petModeStatus { __typename timeStamp value } petModeTemperatureStatus { __typename timeStamp value } cabinClimateDriverTemperature { __typename timeStamp value } gearGuardVideoStatus { __typename timeStamp value } gearGuardVideoMode { __typename timeStamp value } gearGuardVideoTermsAccepted { __typename timeStamp value } defrostDefogStatus { __typename timeStamp value } steeringWheelHeat { __typename timeStamp value } seatFrontLeftHeat { __typename timeStamp value } seatFrontRightHeat { __typename timeStamp value } seatRearLeftHeat { __typename timeStamp value } seatRearRightHeat { __typename timeStamp value } chargerStatus { __typename timeStamp value } seatFrontLeftVent { __typename timeStamp value } seatFrontRightVent { __typename timeStamp value } chargerDerateStatus { __typename timeStamp value } driveMode { __typename timeStamp value } } }"
        }
        headers = {
            'a-sess': self.app_session_token,
            'u-sess': self.user_session_token,
            'csrf-token': self.csrf_token,
            'apollographql-client-name': 'com.rivian.android.consumer'
        }
        response = requests.post(self.GATEWAY_URL, headers=headers, json=request)

        if response.status_code != 200:
            logger.error('Failed to make GraphQL request: {}'.format(response.text))
            return

        data = response.json()
        state = data['data']['vehicleState']

        def field_value(name):
            # Any single field may come back null. The R2 leaves
            # chargerStatus and powerState empty as a matter of course,
            # so read each field on its own instead of bailing out.
            entry = state.get(name)
            return None if entry is None else entry.get('value')

        self.battery_level = field_value('batteryLevel')
        # The car's own charge limit (the maximum set in the car/app).
        # The dashboard shows it next to the automation's night limit so
        # the two caps are never confused; charging stops at the lower.
        self.battery_limit = field_value('batteryLimit')

        # CHANGE (R2 support, added 2026-12-12): the R1 reports plug
        # state in chargerStatus; the R2 never populates that field and
        # reports through chargerState instead. Measured on the R2:
        #   unplugged         -> chargerState 'charging_ready'
        #   plugged, waiting  -> chargerState 'charging_scheduled'
        #   plugged, charging -> chargerState 'charging_active'
        # When chargerStatus exists (R1) it wins and behavior is the
        # stock behavior. If Rivian renames values later, this mapping
        # is the only place that needs editing.
        status = field_value('chargerStatus')
        if status is not None:
            self.charging_status = status
        else:
            charger_state = field_value('chargerState')
            if charger_state == 'charging_active':
                self.charging_status = 'chrgr_sts_connected_charging'
            elif charger_state in ('charging_scheduled', 'charging_complete'):
                self.charging_status = 'chrgr_sts_connected_no_chrg'
            else:
                self.charging_status = 'chrgr_sts_not_connected'
            logger.info('chargerStatus empty; chargerState fallback: {} -> {}'.format(
                charger_state, self.charging_status))

        logger.info('Rivian vehicle data loaded')

    def login(self):
        # check stored session first
        if os.path.exists(self.session_file):
            logger.info('Rivian session found')
            with open(self.session_file) as f:
                data = json.load(f)
                self.app_session_token = data['appSessionToken']
                self.user_session_token = data['userSessionToken']
                self.csrf_token = data['csrfToken']

        # if connection fails, reinitialize
        if not self.init_user_info():
            self.init_session()
            if self.init_user_info():
                # store session for future use
                logger.info('Persisting Rivian session')
                with open(self.session_file, 'w') as f:
                    session_json = {
                        'appSessionToken': self.app_session_token,
                        'userSessionToken': self.user_session_token,
                        'csrfToken': self.csrf_token
                    }
                    json.dump(session_json, f)

    def is_charging(self):
        return self.charging_status == 'chrgr_sts_connected_charging'

    def is_charger_connected(self):
        return self.charging_status in ['chrgr_sts_connected_charging', 'chrgr_sts_connected_no_chrg']

    def get_battery_level(self):
        return self.battery_level

    def get_battery_limit(self):
        return self.battery_limit

    def get_vehicle_image_url(self):
        # Where the dashboard picture comes from, in order:
        # 1. An explicit image URL in the config (vehicle-image-url)
        #    wins over everything; it is the escape hatch for any build
        #    the rules below cannot construct.
        # 2. The R2 visualizer, constructed from build codes the owner
        #    put in the config (vehicle-image-trim / -wheels / -paint,
        #    plus an optional -frame). An explicit setting always beats
        #    the automatic derivation below.
        # 3. The R2 visualizer, derived from the linked vehicle's own
        #    configuration record. This is the normal path for an R2:
        #    the picture follows the car on the account, and a new
        #    owner sets nothing at all. The mobile image service below
        #    predates the R2 and returns R1 renders for it.
        # 4. The mobile image service, which is correct for the R1, and
        #    the fallback when an R2 record is incomplete.
        override = getattr(self.config, 'vehicle_image_url', None)
        if override:
            return override
        trim = getattr(self.config, 'vehicle_image_trim', None)
        wheels = getattr(self.config, 'vehicle_image_wheels', None)
        paint = getattr(self.config, 'vehicle_image_paint', None)
        if trim and wheels and paint:
            return build_r2_visualizer_url(
                trim, wheels, paint,
                getattr(self.config, 'vehicle_image_frame', None))
        derived = derive_r2_visualizer_codes(self.vehicle_model,
                                             self.vehicle_configuration)
        if derived:
            return build_r2_visualizer_url(
                derived[0], derived[1], derived[2],
                getattr(self.config, 'vehicle_image_frame', None))
        request = {
            "operationName": "getVehicleImages",
            "variables": {"extension": "png", "resolution": "@2x", "versionForVehicle": "2"},
            "query": "query getVehicleImages($extension: String, $resolution: String, $versionForVehicle: String) { getVehicleMobileImages(resolution: $resolution, extension: $extension, version: $versionForVehicle) { vehicleId url placement design } }"
        }
        headers = {
            'a-sess': self.app_session_token,
            'u-sess': self.user_session_token,
            'csrf-token': self.csrf_token,
            'apollographql-client-name': 'com.rivian.android.consumer'
        }
        response = requests.post(self.GATEWAY_URL, headers=headers, json=request, timeout=30)

        if response.status_code != 200:
            logger.error('Failed to load vehicle images: HTTP {}'.format(response.status_code))
            return None

        images = (response.json().get('data') or {}).get('getVehicleMobileImages') or []
        images = [img for img in images if img.get('vehicleId') == self.vehicle_id and img.get('url')]
        if not images:
            return None
        side_views = [img for img in images if img.get('placement') == 'side']
        side_views.sort(key=lambda img: img.get('design') != 'dark')
        return (side_views or images)[0]['url']

    def get_current_schedules(self):
        request = {
            "operationName": "GetChargingSchedule",
            "variables": {
                "vehicleId": self.vehicle_id
            },
            "query": "query GetChargingSchedule($vehicleId: String!) { getVehicle(id: $vehicleId) { chargingSchedules { startTime duration location { latitude longitude } amperage enabled weekDays } } }"
        }
        headers = {
            'a-sess': self.app_session_token,
            'u-sess': self.user_session_token,
            'csrf-token': self.csrf_token,
            'apollographql-client-name': 'com.rivian.android.consumer'
        }
        response = requests.post(self.GATEWAY_URL, headers=headers, json=request)

        if response.status_code != 200:
            logger.error('Failed to make GraphQL request: {}'.format(response.text))
            return None

        data = response.json()
        return data['data']['getVehicle']['chargingSchedules']

    def get_current_schedule_amp(self):
        schedules = self.get_current_schedules()
        return schedules[0]['amperage']

    def set_schedule_custom(self, amps=AMPS_MAX):
        new_schedule = {
                "startTime": 0,
                "duration": 1440,
                "location": {
                },
                "amperage": self.AMPS_MAX,
                "enabled": True,
                "weekDays": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
            }

        if amps == 0:
            # Use time-specific schedule that does not overlap with the current time:
            # in the first half of the day use 18:00-19:00; second half — use 6:00-7:00
            current_hour = datetime.now().hour
            new_schedule["startTime"] = 18 * 60 if current_hour < 12 else 6 * 60
            new_schedule["duration"] = 60
        else:
            new_schedule["amperage"] = amps

        current_schedules = self.get_current_schedules()
        # copy the location from the existing schedule
        new_schedule["location"] = current_schedules[0]["location"]

        logger.info('Schedule to be set: {}'.format(new_schedule))

        # Don't make unnecessary updates
        if new_schedule == current_schedules[0]:
            logger.info('No change to the charging schedule. Not updating')
            return

        self.set_charging_schedule(new_schedule)

    def set_schedule_default(self):
        self.set_schedule_custom()

    def set_schedule_off(self):
        self.set_schedule_custom(amps=0)

    def set_schedule_amps(self, amps):
        self.set_schedule_custom(amps=amps)

    def set_charging_schedule(self, schedule):
        logger.info('Updating charging schedule: {}'.format(schedule))
        request = {
            "operationName": "SetChargingSchedule",
            "variables": {
                "vehicleId": self.vehicle_id,
                "chargingSchedules": [schedule]
            },
            "query": "mutation SetChargingSchedule($vehicleId: String!, $chargingSchedules: [InputChargingSchedule!]!) { setChargingSchedules(vehicleId: $vehicleId, chargingSchedules: $chargingSchedules) { success } }"
        }
        headers = {
            'a-sess': self.app_session_token,
            'u-sess': self.user_session_token,
            'csrf-token': self.csrf_token,
            'apollographql-client-name': 'com.rivian.android.consumer'
        }
        response = requests.post(self.GATEWAY_URL, headers=headers, json=request)

        if response.status_code == 200:
            logger.info('Charging schedule updated')
        else:
            logger.error('Failed to make GraphQL request: {}'.format(response.text))
