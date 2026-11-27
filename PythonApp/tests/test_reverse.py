import unittest
from unittest.mock import Mock
from navapp.services import Geocoder, ServiceError
from navapp.storage import Store
from navapp.models import Point
class ReverseTests(unittest.TestCase):
    def test_name_is_cached_and_coordinates_are_sent(self):
        store=Store(':memory:')
        self.addCleanup(store.close)
        transport=Mock(return_value={'name':'Market Circle', 'address':{'city':'Takoradi', 'state':'Western Region', 'county':'Sekondi Takoradi Metropolitan District'}})
        service=Geocoder(store,transport=transport)
        point=Point(4.9,-1.75)
        self.assertEqual(service.reverse(point),'Market Circle, Takoradi')
        self.assertEqual(service.reverse(point),'Market Circle, Takoradi')
        transport.assert_called_once()
        self.assertIn('/reverse?',transport.call_args.args[0])
        self.assertIn('lat=4.9',transport.call_args.args[0])
    def test_missing_address_does_not_cache_fictional_name(self):
        store=Store(':memory:')
        self.addCleanup(store.close)
        service=Geocoder(store,transport=lambda url:{'error':'No coverage'})
        with self.assertRaises(ServiceError): service.reverse(Point(0,0))

    def test_short_address_omits_administrative_fields(self):
        self.assertEqual(Geocoder.short_address({'name':'Cafe', 'address':
            {'road':'John Sarbah Road','suburb':'New Takoradi','city':'Takoradi',
             'county':'District','state':'Western Region','country':'Ghana'}}),
            'Cafe, John Sarbah Road, New Takoradi, Takoradi')
    def test_administrative_only_is_not_a_precise_address(self):
        self.assertIsNone(Geocoder.short_address({'address':{'state':'Western Region'}}))

    def test_android_result_is_cached_without_http_request(self):
        import os, sys, types
        from unittest.mock import patch
        store = Store(':memory:')
        self.addCleanup(store.close)
        transport = Mock()
        native = Mock(return_value='John Sarbah Road, Takoradi')
        with patch.dict(os.environ, {'ANDROID_ARGUMENT':'test'}), patch.dict(sys.modules,
                {'navapp.android_geocoder': types.SimpleNamespace(reverse=native)}):
            service = Geocoder(store, transport=transport)
            self.assertEqual(service.reverse(Point(4.9,-1.75)), 'John Sarbah Road, Takoradi')
            service.reverse(Point(4.9,-1.75))
        native.assert_called_once()
        transport.assert_not_called()

    def test_android_failure_falls_back_to_http(self):
        import os, sys, types
        from unittest.mock import patch
        store = Store(':memory:')
        self.addCleanup(store.close)
        transport = Mock(return_value={'address':{'road':'Market Road'}})
        with patch.dict(os.environ, {'ANDROID_ARGUMENT':'test'}), patch.dict(sys.modules,
                {'navapp.android_geocoder': types.SimpleNamespace(reverse=Mock(side_effect=RuntimeError()))}):
            self.assertEqual(Geocoder(store,transport=transport).reverse(Point(4.9,-1.75)), 'Market Road')
        transport.assert_called_once()

    def test_native_destination_lookup_before_http(self):
        import os, sys, types
        from unittest.mock import patch
        store = Store(':memory:')
        self.addCleanup(store.close)
        point = Point(4.9,-1.75)
        native = Mock(return_value=point)
        transport = Mock()
        with patch.dict(os.environ, {'ANDROID_ARGUMENT':'test'}), patch.dict(sys.modules,
                {'navapp.android_geocoder': types.SimpleNamespace(search=native)}):
            service = Geocoder(store,transport=transport)
            self.assertEqual(service.search('Test junction'),point)
            self.assertEqual(service.search('Test junction'),point)
        native.assert_called_once_with('Test junction')
        transport.assert_not_called()
