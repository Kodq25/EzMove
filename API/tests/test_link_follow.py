import tempfile
import unittest
from pathlib import Path
from fastapi import HTTPException
from fastapi.testclient import TestClient
from API.app import create_app
from API.sharing_store import SharingStore


class LinkFollowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.now=1000.0
        self.store=SharingStore(Path(self.temp.name)/'links.db',clock=lambda:self.now)
        def verify(token):
            if token not in ('host','other'): raise HTTPException(401,'Invalid token')
            return token
        self.client=TestClient(create_app(api_key='x'*32,sharing_store=self.store,identity_verifier=verify))
        self.client.__enter__()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.client.__exit__(None,None,None);self.store.close();self.temp.cleanup()

    def call(self,method,path,user='host',**kwargs):
        return self.client.request(method,'/v1/follow'+path,
            headers={'Authorization':'Bearer '+user},**kwargs)

    def create(self):
        response=self.call('POST','/link',json={'destination':{'latitude':4.89,'longitude':-1.75},'minutes':30})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def verify(self,link):
        return self.client.post('/v1/follow/verify-pin',json={
            'session_id':link['session_id'],'pin':link['pin']})

    def test_pin_gates_location_and_websocket(self):
        link=self.create();sid=link['session_id']
        self.assertNotIn(link['pin'],str(tuple(self.store.db.execute(
            'SELECT * FROM link_sessions').fetchone())))
        self.assertNotEqual(self.client.get(f'/v1/follow/session/{sid}').status_code,200)
        bad=self.client.post('/v1/follow/verify-pin',json={'session_id':sid,'pin':'0000' if link['pin']!='0000' else '0001'})
        self.assertEqual(bad.status_code,403)
        verified=self.verify(link)
        self.assertEqual(verified.status_code,200,verified.text)
        token=verified.json()['access_token']
        state=self.client.get(f'/v1/follow/session/{sid}',params={'access_token':token})
        self.assertEqual(state.status_code,200,state.text)
        with self.client.websocket_connect(f'/v1/follow/ws/{sid}?access_token={token}') as socket:
            self.assertEqual(socket.receive_json()['type'],'locations')

    def test_web_location_and_host_mirror_broadcast_state(self):
        link=self.create();sid=link['session_id'];token=self.verify(link).json()['access_token']
        web=self.client.post('/v1/follow/web/location',json={
            'session_id':sid,'access_token':token,'participant_id':'web_12345678',
            'latitude':4.9,'longitude':-1.7,'accuracy':8,'timestamp':self.now})
        self.assertEqual(web.status_code,200,web.text)
        host=self.call('POST','/internal/host-location',json={
            'session_id':sid,'latitude':4.91,'longitude':-1.71,'accuracy':5,'timestamp':self.now})
        self.assertEqual(host.status_code,200,host.text)
        participants=self.client.get(f'/v1/follow/session/{sid}',params={'access_token':token}).json()['participants']
        self.assertEqual({p['role'] for p in participants},{'host','follower'})
        self.assertEqual(self.call('POST','/internal/host-location','other',json={
            'session_id':sid,'latitude':4.91,'longitude':-1.71,'accuracy':5,'timestamp':self.now}).status_code,403)
        moved=self.call('PUT',f'/session/{sid}/destination',json={'latitude':5.1,'longitude':-1.2})
        self.assertEqual(moved.status_code,200,moved.text)
        state=self.client.get(f'/v1/follow/session/{sid}',params={'access_token':token}).json()
        self.assertEqual(state['destination'],{'latitude':5.1,'longitude':-1.2})
        self.assertEqual(self.client.post('/v1/follow/web/location',json={
            'session_id':sid,'access_token':token,'participant_id':'web_12345678',
            'latitude':4.9,'longitude':-1.7,'accuracy':51,'timestamp':self.now}).status_code,422)

    def test_expiry_and_host_only_deletion(self):
        link=self.create();sid=link['session_id'];token=self.verify(link).json()['access_token']
        self.assertEqual(self.call('DELETE',f'/session/{sid}','other').status_code,403)
        self.now+=1801
        self.assertEqual(self.client.get(f'/v1/follow/session/{sid}',params={'access_token':token}).status_code,404)
        self.assertEqual(self.call('DELETE',f'/session/{sid}').status_code,404)

    def test_host_can_end_link_session(self):
        link=self.create()
        self.assertEqual(self.call('DELETE',f"/session/{link['session_id']}").status_code,200)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM link_sessions').fetchone()[0],0)


if __name__=='__main__':
    unittest.main()
