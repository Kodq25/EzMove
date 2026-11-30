import unittest
from unittest.mock import Mock
from fastapi.testclient import TestClient
from API.app import create_app, Cache
from PythonApp.navapp.models import Point, Route
from PythonApp.navapp.services import ServiceError

KEY = 'test-secret-' + 'a' * 32

class APITest(unittest.TestCase):
    def setUp(self):
        self.router = Mock()
        self.geocoder = Mock()
        self.router.route.return_value = Route((Point(5,-1),Point(6,-2)),1200,180)
        self.geocoder.search.return_value = Point(5,-1)
        self.geocoder.reverse.return_value = 'Anaji'
        self.client = TestClient(create_app(api_key=KEY,router=self.router,geocoder=self.geocoder))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__,None,None,None)
        self.headers = {'X-API-Key':KEY}
        self.body = {'origin':{'latitude':5,'longitude':-1},'destination':{'latitude':6,'longitude':-2}}

    def test_auth_and_health(self):
        self.assertEqual(self.client.get('/health').status_code,200)
        for headers in ({},{'X-API-Key':'wrong'}):
            self.assertEqual(self.client.post('/v1/routes',json=self.body,headers=headers).status_code,401)
        self.router.route.assert_not_called()

    def test_route_units_and_coordinate_order(self):
        response=self.client.post('/v1/routes',json=self.body,headers=self.headers)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['distance_meters'],1200)
        self.assertEqual(response.json()['duration_seconds'],180)
        self.assertEqual(response.json()['geometry']['coordinates'],[[-1,5],[-2,6]])

    def test_invalid_coordinates(self):
        self.body['origin']['latitude']=91
        self.assertEqual(self.client.post('/v1/routes',json=self.body,headers=self.headers).status_code,422)
        self.assertEqual(self.client.get('/v1/reverse?latitude=NaN&longitude=0',headers=self.headers).status_code,422)
        self.router.route.assert_not_called()

    def test_lookup(self):
        self.assertEqual(self.client.get('/v1/geocode?q=Anaji',headers=self.headers).json()['latitude'],5)
        self.assertEqual(self.client.get('/v1/reverse?latitude=5&longitude=-1',headers=self.headers).json()['name'],'Anaji')
        self.assertEqual(self.client.get('/v1/geocode?q=%20',headers=self.headers).status_code,422)

    def test_upstream_error_does_not_leak(self):
        self.router.route.side_effect=ServiceError('private upstream details')
        response=self.client.post('/v1/routes',json=self.body,headers=self.headers)
        self.assertEqual(response.status_code,502)
        self.assertNotIn('private',response.text)

    def test_rate_limit(self):
        with TestClient(create_app(api_key=KEY,geocoder=self.geocoder,rate_limit=1)) as client:
            self.assertEqual(client.get('/v1/geocode?q=Anaji',headers=self.headers).status_code,200)
            self.assertEqual(client.get('/v1/geocode?q=Anaji',headers=self.headers).status_code,429)

    def test_missing_secret_fails_startup(self):
        with self.assertRaises(RuntimeError):
            with TestClient(create_app(api_key='')): pass

    def test_unconfigured_provider(self):
        import os
        from unittest.mock import patch
        with patch.dict(os.environ, {}, clear=True):
            with TestClient(create_app(api_key=KEY)) as client:
                response=client.get('/v1/geocode?q=Anaji',headers=self.headers)
                self.assertEqual(response.status_code,503)

    def test_cache_bounded(self):
        cache=Cache()
        for i in range(1001): cache.set(str(i),i)
        self.assertIsNone(cache.get('0'))
        self.assertEqual(cache.get('1000'),1000)

if __name__ == '__main__': unittest.main()
