"""Run against the local RTDB emulator only: python tests/firebase_rules_check.py.

Start the official database emulator on 127.0.0.1:9000. No live project or
credentials are used. The unsigned identities are accepted only by the emulator.
"""
import base64
import json
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import Request, urlopen
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from navapp.realtime_follow import RealtimeFollowClient
from navapp.follow_errors import FollowError
BASE='http://127.0.0.1:9000'
NS='demo-ezmove'

def admin(method,path,body=None):
    with urlopen(Request(BASE+path+'.json?ns='+NS,data=json.dumps(body).encode() if body is not None else None,
                         headers={'Authorization':'Bearer owner','Content-Type':'application/json'},method=method),timeout=10) as r:
        return json.load(r)

def token(uid):
    def enc(value):return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip('=')
    now=int(time.time())
    return enc({'alg':'none','typ':'JWT'})+'.'+enc({'sub':uid,'user_id':uid,'aud':NS,'iss':'https://securetoken.google.com/'+NS,
           'iat':now,'exp':now+3600,'auth_time':now,'firebase':{'sign_in_provider':'anonymous','identities':{}}})+'.'

class RulesTests(unittest.TestCase):
    def setUp(self):
        admin('PUT','/.settings/rules',json.loads((Path(__file__).resolve().parents[1]/'database.rules.json').read_text()))
        admin('DELETE','/')
        def local(request, **kwargs):
            url=request.full_url.replace('https://test.firebaseio.com',BASE)+'&ns='+NS
            return urlopen(Request(url,data=request.data,headers=dict(request.header_items()),method=request.method),**kwargs)
        self.patch=patch('navapp.realtime_follow.urlopen',side_effect=local);self.patch.start();self.addCleanup(self.patch.stop)
        self.host=self.client('host');self.guest=self.client('guest');self.stranger=self.client('stranger')
    def client(self,uid):
        return RealtimeFollowClient('https://test.firebaseio.com',SimpleNamespace(uid=uid,token=token(uid),authenticate=lambda:None))
    def create(self):return self.host.call('POST','/sessions',{'consent':True,'minutes':5})
    def join(self,s,client=None):return (client or self.guest).call('POST','/join',{'key':s['key']})
    def denied(self,call):
        with self.assertRaises(FollowError) as e:call()
        self.assertEqual(e.exception.status,403)
    def test_private_link_destination_access(self):
        data=self.host.call('POST','/link',{'minutes':5,'destination':{'latitude':5,'longitude':-1}})
        self.guest.call('POST','/join',{'key':data['key']})
        self.assertEqual(self.guest.request('GET','sessions/host/destination')['latitude'],5)
        self.denied(lambda:self.stranger.request('GET','sessions/host/destination'))
        self.denied(lambda:self.guest.request('PUT','sessions/host/destination',{'latitude':6,'longitude':0}))
        self.host.call('DELETE','/session/host')
        self.denied(lambda:self.guest.request('GET','sessions/host/destination'))

    def test_viewer_route_is_private_owned_and_removed_on_leave(self):
        from navapp.models import Point, Route
        from navapp.shared_journey import snapshot
        journey=snapshot(Route((Point(5,-1),Point(5.01,-1)),1000,120),Point(5.01,-1))
        data=self.host.call('POST','/link',{'minutes':5,'journey':journey})
        self.guest.call('POST','/join',{'key':data['key']})
        self.guest.call('PUT','/sessions/host/viewer-route',journey)
        self.assertEqual(self.host.call('GET','/sessions/host')['followers'][0]['journey'],journey)
        self.denied(lambda:self.stranger.request('GET','sessions/host/members/guest/journey'))
        self.stranger.call('POST','/join',{'key':data['key']})
        self.denied(lambda:self.stranger.request('GET','sessions/host/members/guest/journey'))
        self.denied(lambda:self.stranger.request('PUT','sessions/host/members/guest/journey',journey))
        wrong=snapshot(Route((Point(5,-1),Point(6,-1)),1000,120),Point(6,-1))
        self.denied(lambda:self.guest.call('PUT','/sessions/host/viewer-route',wrong))
        self.host.call('PUT','/session/host/journey',wrong)
        self.guest.call('GET','/sessions/host') # heartbeat survives host destination change
        self.guest.call('DELETE','/sessions/host/membership')
        self.assertIsNone(self.host.request('GET','sessions/host/members/guest'))
        self.denied(lambda:self.guest.call('PUT','/sessions/host/viewer-route',wrong))

    def test_follow_me_mode_location_and_route_permissions(self):
        from navapp.models import Point,Route
        from navapp.shared_journey import snapshot
        data=self.host.call('POST','/link',{'mode':'follow_me','minutes':15,'location':{
            'latitude':5,'longitude':-1,'accuracy':5,'captured_at':time.time()}})
        self.guest.call('POST','/join',{'key':data['key']})
        state=self.guest.call('GET','/sessions/host')
        self.assertEqual(state['mode'],'follow_me');self.assertEqual(state['destination']['latitude'],5)
        route=snapshot(Route((Point(5.01,-1),Point(5,-1)),1000,120),Point(5,-1))
        self.guest.call('PUT','/sessions/host/viewer-route',route)
        self.assertEqual(self.host.call('GET','/sessions/host')['followers'][0]['journey'],route)
        self.denied(lambda:self.guest.request('PUT','sessions/host/meta/mode','meet_up'))
        self.denied(lambda:self.host.request('PUT','sessions/host/meta/mode','meet_up'))
        self.host.call('PUT','/sessions/host/location',{'latitude':5.02,'longitude':-1,'accuracy':5,'captured_at':time.time()})
        self.assertEqual(self.guest.call('GET','/sessions/host')['destination']['latitude'],5.02)
        self.host.call('DELETE','/sessions/host/location')
        self.assertIsNone(self.guest.call('GET','/sessions/host')['destination'])

    def test_shared_journey_permissions_and_updates(self):
        from navapp.models import Point, Route
        from navapp.shared_journey import snapshot
        journey=snapshot(Route((Point(5,-1),Point(5.01,-1)),1000,120),Point(5.01,-1))
        data=self.host.call('POST','/link',{'minutes':5,'destination':journey['destination'],'journey':journey})
        self.guest.call('POST','/join',{'key':data['key']})
        self.assertEqual(self.guest.request('GET','sessions/host/journey'),journey)
        self.denied(lambda:self.stranger.request('GET','sessions/host/journey'))
        self.denied(lambda:self.guest.call('PUT','/session/host/journey',journey))
        changed=snapshot(Route((Point(5,-1),Point(5.005,-1.01),Point(5.02,-1)),2000,240),Point(5.02,-1))
        self.host.call('PUT','/session/host/journey',changed)
        result=self.guest.call('GET','/sessions/host')
        self.assertEqual(result['journey'],changed)
        self.assertEqual(result['destination'],changed['destination'])
        invalid=dict(changed,points=[[95,0],[5,0]])
        self.denied(lambda:self.host.request('PUT','sessions/host/journey',invalid))
        self.host.call('DELETE','/session/host')
        self.denied(lambda:self.guest.request('GET','sessions/host/journey'))

    def test_flow_and_permissions(self):
        s=self.create();self.join(s)
        self.denied(lambda:self.stranger.call('GET','/sessions/host'))
        self.denied(lambda:self.guest.request('GET','sessions/host'))
        self.denied(lambda:self.guest.request('GET','sessions/host/secret'))
        self.denied(lambda:self.guest.request('GET','invites'))
        for lat in (4.91,4.911):
            fix={'latitude':lat,'longitude':-1.76,'accuracy':5,'captured_at':time.time()}
            self.host.call('PUT','/sessions/host/location',fix)
            self.assertEqual(self.guest.call('GET','/sessions/host')['location']['latitude'],lat)
        self.denied(lambda:self.guest.call('PUT','/sessions/host/location',fix))
        self.denied(lambda:self.guest.call('DELETE','/sessions/host'))
        self.host.call('DELETE','/sessions/host/location')
        self.assertIsNone(self.guest.call('GET','/sessions/host')['location'])
        self.host.call('DELETE','/sessions/host')
        self.denied(lambda:self.guest.call('GET','/sessions/host'))
    def test_revoke_and_rotate(self):
        s=self.create();self.join(s);self.join(s,self.client('guest2'))
        result=self.host.call('DELETE','/sessions/host/followers/guest')
        self.denied(lambda:self.guest.call('GET','/sessions/host'))
        self.denied(lambda:self.guest.call('POST','/join',{'key':result['key']}))
        self.denied(lambda:self.stranger.call('POST','/join',{'key':s['key']}))
        self.client('guest2').call('GET','/sessions/host')
        self.stranger.call('POST','/join',{'key':result['key']})
    def test_stale_and_expired(self):
        s=self.create();self.join(s)
        admin('PUT','/followV1/sessions/host/location',{'latitude':5,'longitude':-1,'accuracy':5,'updated':int((time.time()-21)*1000)})
        self.denied(lambda:self.guest.request('GET','sessions/host/location'))
        self.assertIsNone(self.guest.call('GET','/sessions/host')['location'])
        admin('PUT','/followV1/sessions/host/meta/expires',int((time.time()-1)*1000))
        self.denied(lambda:self.guest.call('GET','/sessions/host'))
        self.denied(lambda:self.stranger.call('POST','/join',{'key':s['key']}))
    def test_forged_members_and_invalid_updates(self):
        s=self.create()
        self.denied(lambda:self.guest.request('PUT','sessions/host/members/guest',{'key':'x'*22,'seen':{'.sv':'timestamp'}}))
        self.denied(lambda:self.guest.request('PUT','sessions/host/members/stranger',{'key':s['key'],'seen':{'.sv':'timestamp'}}))
        self.denied(lambda:self.host.request('PUT','sessions/host/location',{'latitude':95,'longitude':0,'accuracy':5,'updated':{'.sv':'timestamp'}}))
        self.denied(lambda:self.host.request('PUT','sessions/host/location',{'latitude':5,'longitude':0,'accuracy':100,'updated':{'.sv':'timestamp'}}))
        self.denied(lambda:self.host.request('PUT','sessions/host/location',{'latitude':5,'longitude':0,'accuracy':5,'updated':int((time.time()-30)*1000)}))
    def test_leave(self):
        s=self.create();self.join(s)
        self.guest.call('DELETE','/sessions/host/membership')
        self.denied(lambda:self.guest.call('GET','/sessions/host'))
    def test_no_anonymous_database_access(self):
        self.create()
        from urllib.error import HTTPError
        with self.assertRaises(HTTPError):urlopen(BASE+'/followV1/sessions/host.json?ns='+NS)

if __name__=='__main__':unittest.main(verbosity=2)
