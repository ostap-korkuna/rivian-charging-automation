# Tests for the dashboard vehicle picture: the R2 visualizer address
# builder, the derivation from the linked vehicle's own configuration
# record, and the precedence between the image sources.
#
# Run from the repo root:  python3 -m unittest discover -s tests
# Needs only the standard library plus the app's own requests module.

import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..',
                                'charging_automation'))

import RivianAPI
from RivianAPI import RivianAPI as API
from RivianAPI import build_r2_visualizer_url, derive_r2_visualizer_codes

# The configuration records below are real shapes from the Rivian API:
# an R2 Performance on 20 inch all-terrains in Catalina Cove, and an
# R1T Adventure in Forest Green on 21 inch road wheels.
R2_RECORD = {
    'trim_id': 'BLD-PRF2', 'trim_name': 'R2 Performance',
    'wheel_id': 'WHL-20AT', 'paint_id': 'EXP-CBL',
}
R1_RECORD = {
    'trim_id': 'PKG-ADV', 'trim_name': 'Adventure Package',
    'wheel_id': 'WHL-1RD', 'paint_id': 'EXP-FGR',
}
VERIFIED_R2_URL = ('https://media.rivian.com/image/upload/'
                   'dpr_auto/f_auto/q_auto:good,f_auto,c_lfill/v4/'
                   'gold-iris/visualizer/360/performance/20AT/EXP-CBL/00018.png')
SERVICE_URL = 'https://images.example.test/vehicle-side.png'


def make_api(model=None, configuration=None, **config_values):
    # Build an API object without logging in: only the fields
    # get_vehicle_image_url reads are populated.
    api = object.__new__(API)
    values = dict(vehicle_image_url=None, vehicle_image_trim=None,
                  vehicle_image_wheels=None, vehicle_image_paint=None,
                  vehicle_image_frame=None)
    values.update(config_values)
    api.config = types.SimpleNamespace(**values)
    api.vehicle_id = 'veh-1'
    api.vehicle_model = model
    api.vehicle_configuration = configuration
    api.app_session_token = 'a'
    api.user_session_token = 'u'
    api.csrf_token = 'c'
    return api


def fake_service_post(*args, **kwargs):
    response = mock.Mock()
    response.status_code = 200
    response.json.return_value = {'data': {'getVehicleMobileImages': [
        {'vehicleId': 'veh-1', 'url': SERVICE_URL,
         'placement': 'side', 'design': 'dark'}]}}
    return response


class DeriveCodesTest(unittest.TestCase):
    def test_r2_record_maps_to_visualizer_codes(self):
        self.assertEqual(derive_r2_visualizer_codes('R2', R2_RECORD),
                         ('performance', '20AT', 'EXP-CBL'))

    def test_derived_codes_build_the_verified_url(self):
        codes = derive_r2_visualizer_codes('R2', R2_RECORD)
        self.assertEqual(build_r2_visualizer_url(*codes), VERIFIED_R2_URL)

    def test_r1_record_is_not_constructed(self):
        # The visualizer serves R2 renders only; an R1 keeps the
        # mobile image service.
        self.assertIsNone(derive_r2_visualizer_codes('R1T', R1_RECORD))

    def test_unknown_trim_falls_back_to_the_option_name(self):
        record = dict(R2_RECORD, trim_id='BLD-STD9',
                      trim_name='R2 Standard')
        self.assertEqual(derive_r2_visualizer_codes('R2', record),
                         ('standard', '20AT', 'EXP-CBL'))

    def test_incomplete_record_returns_none(self):
        self.assertIsNone(derive_r2_visualizer_codes(
            'R2', dict(R2_RECORD, wheel_id=None)))
        self.assertIsNone(derive_r2_visualizer_codes('R2', None))
        self.assertIsNone(derive_r2_visualizer_codes(None, R2_RECORD))


class PrecedenceTest(unittest.TestCase):
    def test_explicit_url_wins_over_everything(self):
        api = make_api('R2', R2_RECORD,
                       vehicle_image_url='https://img.example/own.png')
        with mock.patch.object(RivianAPI.requests, 'post',
                               side_effect=fake_service_post) as post:
            self.assertEqual(api.get_vehicle_image_url(),
                             'https://img.example/own.png')
            post.assert_not_called()

    def test_config_codes_beat_derivation(self):
        api = make_api('R2', R2_RECORD, vehicle_image_trim='standard',
                       vehicle_image_wheels='20RD',
                       vehicle_image_paint='EXP-WHT')
        with mock.patch.object(RivianAPI.requests, 'post',
                               side_effect=fake_service_post) as post:
            url = api.get_vehicle_image_url()
            post.assert_not_called()
        self.assertIn('/standard/20RD/EXP-WHT/', url)

    def test_derivation_beats_the_image_service(self):
        api = make_api('R2', R2_RECORD)
        with mock.patch.object(RivianAPI.requests, 'post',
                               side_effect=fake_service_post) as post:
            self.assertEqual(api.get_vehicle_image_url(), VERIFIED_R2_URL)
            post.assert_not_called()

    def test_r1_uses_the_image_service(self):
        api = make_api('R1T', R1_RECORD)
        with mock.patch.object(RivianAPI.requests, 'post',
                               side_effect=fake_service_post):
            self.assertEqual(api.get_vehicle_image_url(), SERVICE_URL)

    def test_incomplete_r2_record_falls_back_to_the_service(self):
        api = make_api('R2', dict(R2_RECORD, paint_id=None))
        with mock.patch.object(RivianAPI.requests, 'post',
                               side_effect=fake_service_post):
            self.assertEqual(api.get_vehicle_image_url(), SERVICE_URL)


if __name__ == '__main__':
    unittest.main()
