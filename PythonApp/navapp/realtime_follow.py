"""Direct Firebase Realtime Database transport for foreground Follow Me.

Only Firebase ID tokens are used. Polling/heartbeat replaces SDK onDisconnect;
security rules deny stale location reads independently of the UI.
"""
import json
import re
import secrets
import time
from urllib.parse import urlencode, urlsplit, unquote
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from .follow_errors import FollowError
from .shared_journey import parse as parse_journey

STAMP = {'.sv': 'timestamp'}


class RealtimeFollowClient:
    def __init__(self, database_url, auth, functions_region='us-central1', clock=time.time):
        parts = urlsplit(database_url)
        if (parts.scheme != 'https' or not parts.hostname or parts.username or parts.password
                or parts.port not in (None, 443) or parts.query or parts.fragment
                or parts.path not in ('', '/')
                or not parts.hostname.endswith(('.firebaseio.com', '.firebasedatabase.app'))):
            raise ValueError('Use the HTTPS Firebase Realtime Database root URL')
        self.url = database_url.rstrip('/')
        self.auth, self.clock = auth, clock
        self.functions_region = functions_region
        self.pending_invite = None

    def request(self, method, path, body=None):
        self.auth.authenticate()
        url = self.url + '/followV1/' + path + '.json?' + urlencode({'auth': self.auth.token})
        payload = json.dumps(body, allow_nan=False).encode() if body is not None else None
        try:
            with urlopen(Request(url, data=payload, headers={'Content-Type': 'application/json'},
                                 method=method), timeout=8) as response:
                raw = response.read(1048577)
                if len(raw) > 1048576:
                    raise FollowError('Sharing response is too large')
                return json.loads(raw)
        except HTTPError as error:
            error.close()
            if error.code in (401, 403):
                raise FollowError('Session unavailable, expired, or access revoked.', 403) from None
            raise FollowError('Sharing service unavailable. Please try again.', error.code) from None
        except (URLError, OSError, ValueError):
            raise FollowError('Connection interrupted. Please try again.') from None

    @staticmethod
    def segment(value):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
            raise FollowError('Invalid session or user.', 422)
        return value

    def remove_invite(self, key):
        if key:
            self.request('DELETE', 'invites/' + self.segment(key))

    def call(self, method, path, body=None):
        self.auth.authenticate()
        uid = self.segment(self.auth.uid)
        if method == 'POST' and path == '/link':
            value = dict(body or {}, consent=True)
            data = self.create(uid, value)
            return {'session_id':data['id'], 'key':data['key'],
                    'link':'https://ezmove-web.vercel.app/join#'+data['key'],
                    'expires_at':data['expires_at'], 'mode':value.get('mode','meet_up'), 'destination':value.get('destination'), 'journey':value.get('journey')}
        if method == 'DELETE' and path.startswith('/session/') and len(path.split('/')) == 3:
            return self.call('DELETE','/sessions/'+self.segment(path.rsplit('/',1)[-1]))
        if method == 'PUT' and path.startswith('/sessions/') and path.endswith('/viewer-route'):
            sid = self.segment(path.split('/')[2])
            parse_journey(body)
            self.request('PUT', 'sessions/'+sid+'/members/'+uid+'/journey', body)
            return {'status':'active'}
        if method == 'PUT' and path.startswith('/session/') and path.endswith('/journey'):
            sid = self.segment(path.split('/')[2])
            destination, _ = parse_journey(body)
            self.request('PATCH','sessions/'+sid, {'journey':body, 'destination':{
                'latitude':destination.latitude,'longitude':destination.longitude}})
            return {'status':'active'}
        if method == 'PUT' and path.startswith('/session/') and path.endswith('/destination'):
            sid = self.segment(path.split('/')[2])
            self.request('PUT','sessions/'+sid+'/destination',body)
            return {'status':'active'}
        if method == 'POST' and path == '/internal/host-location':
            value = dict(body or {})
            sid = self.segment(value.pop('session_id',''))
            value['captured_at'] = value.pop('timestamp',0)
            return self.call('PUT','/sessions/'+sid+'/location',value)
        if method == 'POST' and path == '/sessions':
            return self.create(uid, body or {})
        if method == 'POST' and path == '/join':
            return self.join(uid, (body or {}).get('key',''))
        parts = path.strip('/').split('/')
        if len(parts) < 2 or parts[0] != 'sessions':
            raise FollowError('Unknown sharing action', 422)
        sid = self.segment(parts[1])
        root = 'sessions/' + sid
        if method == 'GET' and len(parts) == 2:
            return self.read(sid, uid)
        if method == 'DELETE' and len(parts) == 2:
            # Deleting the session revokes access first; orphan invitations cannot
            # grant access and expire by rules, even if invite cleanup fails.
            old = self.request('GET', root) if uid == sid else None
            self.request('DELETE', root)
            if old:
                try: self.remove_invite(old.get('secret'))
                except FollowError: pass
            return {'status': 'ended'}
        if len(parts) == 3 and parts[2] == 'location':
            if method == 'DELETE':
                self.request('DELETE', root + '/location')
            elif method == 'PUT':
                value = dict(body or {})
                captured = value.pop('captured_at', 0)
                if not self.clock()-20 <= captured <= self.clock()+5:
                    raise FollowError('Waiting for a fresh location', 422)
                value['updated'] = round(captured * 1000)
                self.request('PUT', root + '/location', value)
            else: raise FollowError('Unknown sharing action', 422)
            return {'status': 'active'}
        if method == 'DELETE' and parts[2:] == ['membership']:
            self.request('DELETE', root + '/members/' + uid)
            return {'status': 'left'}
        if method == 'DELETE' and len(parts) == 4 and parts[2] == 'followers':
            follower = self.segment(unquote(parts[3]))
            key = secrets.token_urlsafe(16)
            old = self.request('GET', root)
            self.request('PATCH', root, {'secret': key, 'revoked/'+follower: True,
                                         'members/'+follower: None})
            # Revocation is atomic even if publishing the replacement invite fails.
            self.pending_invite = (key, {'host': sid, 'expires': old['meta']['expires']})
            self.publish_pending_invite()
            try: self.remove_invite(old['secret'])
            except FollowError: pass
            return {'key': key, 'status': 'revoked'}
        raise FollowError('Unknown sharing action', 422)

    def publish_pending_invite(self):
        if self.pending_invite:
            key, value = self.pending_invite
            self.request('PUT', 'invites/'+key, value)
            self.pending_invite = None

    def create(self, uid, body):
        minutes = body.get('minutes', 30)
        if body.get('consent') is not True or type(minutes) is not int or not 5 <= minutes <= 120:
            raise FollowError('Consent and a valid duration are required', 422)
        mode=body.get('mode','meet_up')
        if mode not in ('meet_up','follow_me'): raise FollowError('Invalid sharing mode',422)
        initial=None
        if mode=='follow_me':
            from .models import Point, Fix
            initial=dict(body.get('location') or {})
            captured=initial.pop('captured_at',0)
            try: Fix(Point(initial['latitude'],initial['longitude']),initial['accuracy'])
            except (KeyError,ValueError,TypeError): raise FollowError('A fresh accurate location is required',422) from None
            if initial['accuracy']>50 or not self.clock()-15<=captured<=self.clock()+5:
                raise FollowError('A fresh accurate location is required',422)
            initial['updated']=round(captured*1000)
        key = secrets.token_urlsafe(16)
        root = 'sessions/' + uid
        old = self.request('GET', root)
        expires = round((self.clock()+minutes*60)*1000)
        value={'meta': {'created': STAMP, 'expires': expires, 'mode':mode}, 'secret': key}
        if initial: value['location']=initial
        if body.get('destination') is not None:
            from .models import Point
            point=Point(**body['destination'])
            value['destination']={'latitude':point.latitude,'longitude':point.longitude}
        if body.get('journey') is not None:
            point, _ = parse_journey(body['journey'])
            value['journey'] = body['journey']
            value['destination'] = {'latitude':point.latitude,'longitude':point.longitude}
        self.request('PUT', root, value)
        try:
            self.request('PUT', 'invites/'+key, {'host': uid, 'expires': expires})
        except FollowError:
            # Best effort rollback; rules still bound an unreachable session's life.
            try: self.request('DELETE', root)
            except FollowError: pass
            raise
        if old:
            try: self.remove_invite(old.get('secret'))
            except FollowError: pass
        return {'id': uid, 'key': key, 'expires_at': expires/1000, 'status': 'active'}

    def join(self, uid, key):
        if not re.fullmatch(r'[A-Za-z0-9_-]{22}', key):
            raise FollowError('Enter the full sharing key.', 422)
        invite = self.request('GET', 'invites/'+key)
        if not invite: raise FollowError('Invalid or expired sharing key.', 404)
        sid = self.segment(invite['host'])
        if sid == uid: raise FollowError('You cannot follow yourself.', 409)
        self.request('PUT', 'sessions/'+sid+'/members/'+uid, {'key': key, 'seen': STAMP})
        return {'id': sid, 'expires_at': invite['expires']/1000, 'status': 'active'}

    def read(self, sid, uid):
        root = 'sessions/'+sid
        if sid == uid:
            self.publish_pending_invite()
            data = self.request('GET', root)
            if not data or data['meta']['expires'] <= self.clock()*1000:
                raise FollowError('Session ended or expired.', 404)
            followers = [{'id': member, 'connected': value['seen'] > (self.clock()-20)*1000, 'journey':value.get('journey')}
                         for member, value in data.get('members', {}).items()
                         if not data.get('revoked', {}).get(member)]
            location = data.get('location'); meta = data['meta']
        else:
            meta = self.request('GET', root+'/meta')
            if not meta: raise FollowError('Session ended or expired.', 404)
            self.request('PATCH', root+'/members/'+uid, {'seen': STAMP})
            try: location = self.request('GET', root+'/location')
            except FollowError as error:
                if error.status != 403: raise
                # Rules intentionally deny stale location reads. Recheck membership
                # to distinguish that from revocation or stop between requests.
                self.request('GET', root+'/meta')
                location = None
            followers = []
        journey = data.get('journey') if sid == uid else self.request('GET',root+'/journey')
        destination = (journey.get('destination') if journey else (data.get('destination') if sid == uid else self.request('GET',root+'/destination')))
        if location:
            location = dict(location, updated=location['updated']/1000)
            if not 0 <= self.clock()-location['updated'] <= 20:
                location = None
        mode=meta.get('mode','meet_up')
        if mode=='follow_me':
            journey=None
            destination={'latitude':location['latitude'],'longitude':location['longitude']} if location else None
        return {'id': sid, 'expires_at': meta['expires']/1000, 'status': 'active', 'mode':mode,
                'location': location, 'followers': followers, 'journey':journey, 'destination':destination,
                **({'key': data['secret']} if sid == uid else {})}
