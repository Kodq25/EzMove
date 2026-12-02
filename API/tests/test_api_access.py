import hashlib
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from API.api_store import APIStore
from API.app import create_app
from PythonApp.navapp.models import Point


NAV_KEY = 'legacy-secret-' + 'l' * 32
ADMIN_KEY = 'admin-secret-' + 'a' * 32


class CustomerAPITest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.api_db = os.path.join(self.temp.name, 'api.db')
        self.store = APIStore(self.api_db)
        self.addCleanup(self.store.close)
        self.router = Mock()
        self.geocoder = Mock()
        self.geocoder.search.return_value = Point(5, -1)
        self.app = create_app(api_key=NAV_KEY, admin_api_key=ADMIN_KEY, api_store=self.store,
                              router=self.router, geocoder=self.geocoder)
        self.env = patch.dict(os.environ, {'NAVAPI_DATABASE': os.path.join(self.temp.name, 'api-runtime.db')})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def make_customer(self):
        response = self.client.post('/v1/admin/customers', headers={'X-Admin-API-Key': ADMIN_KEY},
                                    json={'name': 'Swift Delivery', 'contact_email': 'ops@example.com'})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_admin_creates_customer_and_key_is_hashed(self):
        result = self.make_customer()
        self.assertTrue(result['initial_key'].startswith('ezm_live_'))
        row = self.store.db.execute('SELECT key_hash,key_prefix FROM api_keys').fetchone()
        self.assertEqual(row['key_hash'], hashlib.sha256(result['initial_key'].encode()).hexdigest())
        self.assertEqual(row['key_prefix'], result['initial_key'][:12])
        self.assertNotEqual(row['key_hash'], result['initial_key'])

    def test_customer_key_management_usage_and_revocation(self):
        initial = self.make_customer()
        key = initial['initial_key']
        headers = {'X-API-Key': key}
        me = self.client.get('/v1/api/me', headers=headers)
        self.assertEqual(me.status_code, 200, me.text)
        self.assertEqual(me.json()['customer']['email'], 'ops@example.com')
        self.assertNotIn(key, me.text)
        for record in me.json()['keys']:
            self.assertNotIn('key', record)
            self.assertNotIn('key_hash', record)
        geocoded = self.client.get('/v1/geocode?q=Accra', headers=headers)
        self.assertEqual(geocoded.status_code, 200)
        usage = self.client.get('/v1/api/usage?group_by=day', headers=headers).json()
        self.assertEqual(usage['by_endpoint']['/v1/geocode'], 1)
        generated = self.client.post('/v1/api/keys', headers=headers)
        self.assertEqual(generated.status_code, 201)
        new_key = generated.json()['key']
        self.assertEqual(len(self.client.get('/v1/api/keys', headers=headers).json()['keys']), 2)
        revoked = self.client.delete('/v1/api/keys/' + generated.json()['id'], headers=headers)
        self.assertEqual(revoked.status_code, 200)
        self.assertEqual(self.client.get('/v1/geocode?q=Accra', headers={'X-API-Key': new_key}).status_code, 401)
        self.assertEqual(self.client.get('/v1/geocode?q=Accra', headers=headers).status_code, 200)

    def test_scope_and_legacy_compatibility(self):
        customer = self.make_customer()['customer']
        restricted = self.store.create_api_key(customer['id'], scopes=('routes:read',))['key']
        self.assertEqual(self.client.get('/v1/geocode?q=Accra', headers={'X-API-Key': restricted}).status_code, 403)
        self.assertEqual(self.client.get('/v1/geocode?q=Accra', headers={'X-API-Key': NAV_KEY}).status_code, 200)
        self.assertEqual(self.client.get('/v1/api/me', headers={'X-API-Key': NAV_KEY}).status_code, 403)

    def test_admin_auth_and_customer_deactivation(self):
        customer = self.make_customer()
        self.assertEqual(self.client.get('/v1/admin/customers').status_code, 401)
        rows = self.client.get('/v1/admin/customers', headers={'X-Admin-API-Key': ADMIN_KEY}).json()['customers']
        self.assertEqual(len(rows), 1)
        response = self.client.put('/v1/admin/customers/' + customer['customer']['id'],
            headers={'X-Admin-API-Key': ADMIN_KEY}, json={'is_active': False})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get('/v1/api/me', headers={'X-API-Key': customer['initial_key']}).status_code, 401)

    def test_customer_rate_limit(self):
        customer = self.make_customer()['customer']
        limited = self.store.create_api_key(customer['id'], rate_limit_per_min=1)['key']
        headers = {'X-API-Key': limited}
        self.assertEqual(self.client.get('/v1/geocode?q=Accra', headers=headers).status_code, 200)
        response = self.client.get('/v1/geocode?q=Accra', headers=headers)
        self.assertEqual(response.status_code, 429)
        self.assertIn('Retry-After', response.headers)


if __name__ == '__main__':
    unittest.main()
