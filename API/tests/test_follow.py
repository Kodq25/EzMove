import tempfile
import unittest
from pathlib import Path
from fastapi import HTTPException
from fastapi.testclient import TestClient
from API.app import create_app
from API.sharing_store import SharingStore


class FollowAPITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.now=1000.
        self.store=SharingStore(Path(self.temp.name)/'test.db',clock=lambda:self.now)
        def verify(token):
            if token not in ('host','follower','stranger'): raise HTTPException(401,'Invalid token')
            return token
        self.client=TestClient(create_app(api_key='x'*32,sharing_store=self.store,identity_verifier=verify))
        self.client.__enter__()
        self.addCleanup(self.cleanup)
    def cleanup(self):
        self.client.__exit__(None,None,None);self.store.close();self.temp.cleanup()
    def call(self,method,path,user='host',**kwargs):
        return self.client.request(method,'/v1/follow'+path,headers={'Authorization':'Bearer '+user},**kwargs)
    def create(self):
        r=self.call('POST','/sessions',json={'consent':True,'minutes':5})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()
    def join(self,session):
        return self.call('POST','/join','follower',json={'key':session['key']})
    def fix(self,sid,lat=5):
        return self.call('PUT',f'/sessions/{sid}/location',json={'latitude':lat,'longitude':-1,'accuracy':5,'captured_at':self.now})

    def test_two_users_moving_and_stop(self):
        s=self.create();sid=s['id'];self.assertEqual(self.join(s).status_code,200)
        for lat in (5,5.001,5.002):
            self.now+=5;self.assertEqual(self.fix(sid,lat).status_code,200)
            r=self.call('GET',f'/sessions/{sid}','follower')
            self.assertEqual(r.json()['location']['latitude'],lat)
        host=self.call('GET',f'/sessions/{sid}').json()
        self.assertTrue(host['followers'][0]['connected'])
        self.assertEqual(self.call('DELETE',f'/sessions/{sid}').status_code,200)
        self.assertEqual(self.call('GET',f'/sessions/{sid}','follower').status_code,404)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM live_members').fetchone()[0],0)

    def test_unauthorized_cannot_read_or_write(self):
        s=self.create();sid=s['id']
        self.assertEqual(self.call('GET',f'/sessions/{sid}','stranger').status_code,403)
        self.join(s)
        self.assertEqual(self.call('DELETE',f'/sessions/{sid}','follower').status_code,403)
        self.assertEqual(self.call('PUT',f'/sessions/{sid}/location','follower',json={'latitude':5,'longitude':-1,'accuracy':5,'captured_at':self.now}).status_code,403)
        self.assertEqual(self.call('GET',f'/sessions/{sid}','fake').status_code,401)

    def test_expiry_and_disconnect_hide_location(self):
        s=self.create();sid=s['id'];self.join(s);self.fix(sid)
        self.now+=21
        self.assertIsNone(self.call('GET',f'/sessions/{sid}','follower').json()['location'])
        self.assertIsNone(self.store.db.execute('SELECT latitude FROM live_sessions').fetchone()[0])
        self.now+=300
        self.assertEqual(self.call('GET',f'/sessions/{sid}','follower').status_code,404)

    def test_revoke_rotates_key_and_blocks_rejoin(self):
        s=self.create();sid=s['id'];self.join(s)
        r=self.call('DELETE',f'/sessions/{sid}/followers/follower')
        self.assertNotEqual(r.json()['key'],s['key'])
        self.assertEqual(self.call('GET',f'/sessions/{sid}','follower').status_code,403)
        self.assertEqual(self.call('POST','/join','stranger',json={'key':s['key']}).status_code,404)
        self.assertEqual(self.call('POST','/join','follower',json={'key':r.json()['key']}).status_code,403)

    def test_key_limits_and_hashed_storage(self):
        s=self.create()
        self.assertNotIn(s['key'],str(tuple(self.store.db.execute('SELECT * FROM live_sessions').fetchone())))
        for _ in range(5): self.assertEqual(self.call('POST','/join','stranger',json={'key':'a'*22}).status_code,404)
        self.assertEqual(self.call('POST','/join','stranger',json={'key':s['key']}).status_code,429)

    def test_consent_and_stale_fix(self):
        self.assertEqual(self.call('POST','/sessions',json={'consent':False}).status_code,422)
        s=self.create()
        self.assertEqual(self.call('PUT',f"/sessions/{s['id']}/location",json={'latitude':5,'longitude':-1,'accuracy':5,'captured_at':900}).status_code,422)
        self.fix(s['id'])
        self.call('DELETE',f"/sessions/{s['id']}/location")
        self.assertIsNone(self.call('GET',f"/sessions/{s['id']}").json()['location'])
