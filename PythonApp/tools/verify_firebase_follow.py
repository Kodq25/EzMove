"""Explicit live check using disposable Firebase identities, never app user data.
Run from the repository: .venv/Scripts/python.exe PythonApp/tools/verify_firebase_follow.py --live
"""
import argparse
import json
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from navapp.cloud import FirebaseSync
from navapp.realtime_follow import RealtimeFollowClient
from navapp.follow_errors import FollowError
from navapp.models import Point, Route
from navapp.shared_journey import snapshot
from navapp.services import request_json

class MemoryStore:
    def __init__(self): self.values={}
    def get(self,key):return self.values.get(key)
    def set(self,key,value):self.values[key]=value

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--live',action='store_true',required=True);parser.parse_args()
    config=json.loads((Path(__file__).resolve().parents[1]/'config.json').read_text())['firebase']
    users=[];session=None;host=None;failed=False
    try:
        for _ in range(3):
            auth=FirebaseSync(MemoryStore(),config['api_key'],config['project_id'])
            auth.authenticate();users.append(auth)
        host,guest,stranger=[RealtimeFollowClient(config['database_url'],auth) for auth in users]
        journey=snapshot(Route((Point(4.91,-1.76),Point(4.92,-1.76)),1000,120),Point(4.92,-1.76))
        session=host.call('POST','/link',{'minutes':5,'destination':journey['destination'],'journey':journey})
        session['id']=session['session_id']
        assert session['link'].endswith('#'+session['key'])
        sid=session['id'];path='/sessions/'+sid
        guest.call('POST','/join',{'key':session['key']})
        assert guest.request('GET','sessions/'+sid+'/destination')['latitude']==4.92
        assert guest.call('GET',path)['journey']==journey
        changed=snapshot(Route((Point(4.91,-1.76),Point(4.915,-1.77),Point(4.93,-1.76)),2000,240),Point(4.93,-1.76))
        host.call('PUT','/session/'+sid+'/journey',changed)
        shared=guest.call('GET',path)
        assert shared['journey']==changed and shared['destination']==changed['destination']
        def denied(action):
            try:action()
            except FollowError as error:
                if error.status==403:return
                raise
            raise RuntimeError('Security check failed: unauthorized operation allowed')
        guest.call('PUT',path+'/viewer-route',changed)
        assert host.call('GET',path)['followers'][0]['journey']==changed
        denied(lambda:stranger.request('GET','sessions/'+sid+'/members/'+users[1].uid+'/journey'))
        denied(lambda:stranger.call('GET',path))
        denied(lambda:guest.request('GET','sessions/'+sid+'/secret'))
        for lat in (4.91,4.911):
            fix={'latitude':lat,'longitude':-1.76,'accuracy':5,'captured_at':time.time()}
            host.call('PUT',path+'/location',fix)
            assert guest.call('GET',path)['location']['latitude']==lat
        denied(lambda:guest.call('PUT',path+'/location',fix))
        host.call('DELETE',path+'/location')
        assert guest.call('GET',path)['location'] is None
        result=host.call('DELETE',path+'/followers/'+users[1].uid)
        denied(lambda:guest.call('GET',path))
        denied(lambda:guest.call('POST','/join',{'key':result['key']}))
        host.call('DELETE',path);session=None
        denied(lambda:guest.call('GET',path))
        session=host.call('POST','/link',{'mode':'follow_me','minutes':5,'location':{
            'latitude':4.91,'longitude':-1.76,'accuracy':5,'captured_at':time.time()}})
        session['id']=session['session_id'];sid=session['id'];path='/sessions/'+sid
        guest.call('POST','/join',{'key':session['key']})
        state=guest.call('GET',path)
        assert state['mode']=='follow_me' and state['destination']['latitude']==4.91
        host.call('PUT',path+'/location',{'latitude':4.912,'longitude':-1.76,'accuracy':5,'captured_at':time.time()})
        assert guest.call('GET',path)['destination']['latitude']==4.912
        host.call('DELETE',path+'/location')
        assert guest.call('GET',path)['destination'] is None
        host.call('DELETE',path);session=None
        print('PASS live Firebase: Meet Up and Follow Me, create/join, host and viewer routes, destination updates, movement, pause, revoke, stop, unauthorized access')
    except Exception as error:
        failed=True
        print('Live check failed:',type(error).__name__,str(error))
    finally:
        cleanup=True
        if session and host:
            try:host.call('DELETE','/sessions/'+session['id'])
            except Exception:cleanup=False
        for auth in users:
            try:request_json('https://identitytoolkit.googleapis.com/v1/accounts:delete?key='+config['api_key'],{'idToken':auth.token})
            except Exception:cleanup=False
        print('Temporary identities/session cleaned up' if cleanup else 'Cleanup incomplete; review Firebase test records')
        failed=failed or not cleanup
    return int(failed)

if __name__=='__main__':raise SystemExit(main())
