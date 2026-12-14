# Charging Automation Config

import json


class Config:
    def __init__(self, config_file):
        self.config_file = config_file
        self.rivian_user = None
        self.rivian_pass = None
        self.enphase_token = None
        self.enphase_gateway_sn = None
        self.enphase_gateway_host = None
        self.night_time_start = None
        self.night_time_end = None
        self.vehicle_image_url = None
        self.vehicle_image_trim = None
        self.vehicle_image_wheels = None
        self.vehicle_image_paint = None
        self.vehicle_image_frame = None
        self.latitude = None
        self.longitude = None

        with open(self.config_file) as f:
            data = json.load(f)
            self.rivian_user = data['rivian-user']
            self.rivian_pass = data['rivian-pass']
            self.enphase_token = data['enphase-token']
            self.enphase_gateway_sn = data['enphase-gateway-sn']
            self.enphase_gateway_host = data['enphase-gateway-host']
            self.night_time_start = data['night-time-start']
            self.night_time_end = data['night-time-end']
            # Optional, so config files written before this field existed
            # keep working: an explicit dashboard vehicle image URL.
            self.vehicle_image_url = data.get('vehicle-image-url')
            # Optional R2 visualizer build codes. When trim, wheels and
            # paint are all set, the dashboard picture is constructed from
            # Rivian's R2 visualizer renders of that exact build instead
            # of polling the mobile image service, whose catalog predates
            # the R2. The frame picks the view angle and is optional.
            # See CONFIG-GUIDE.md for where to find your codes.
            self.vehicle_image_trim = data.get('vehicle-image-trim')
            self.vehicle_image_wheels = data.get('vehicle-image-wheels')
            self.vehicle_image_paint = data.get('vehicle-image-paint')
            self.vehicle_image_frame = data.get('vehicle-image-frame')
            # Optional location. When both are set, the night window
            # runs from local sunset to local sunrise instead of the
            # fixed hours (see is_night_time in ChargingAutomation.py).
            # Empty strings in a copied example config count as unset.
            self.latitude = data.get('latitude') or None
            self.longitude = data.get('longitude') or None
