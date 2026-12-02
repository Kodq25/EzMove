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
                raw = response.read(262145)
                if len(raw) > 262144:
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
        if method == 'POST' and path == '/link':
            value = dict(body or {})
            value['consent'] = True
            return self.call_function('createFollowLink', value)
        if method == 'DELETE' and path.startswith('/session/') and len(path.split('/')) == 3:
            return self.call_function('deleteFollowLink', {'session_id': self.segment(path.rsplit('/', 1)[-1])})
        if method == 'PUT' and path.startswith('/session/') and path.endswith('/destination'):
            sid = self.segment(path.split('/')[2])
            point = dict(body or {})
            point['latitude'] = float(point['latitude'])
            point['longitude'] = float(point['longitude'])
            self.request('PUT', 'links/' + sid + '/destination', point)
            return {'status': 'active'}
        if method == 'POST' and path == '/internal/host-location':
            value = dict(body or {})
            sid = self.segment(value.pop('session_id', ''))
            captured = value.pop('timestamp', 0)
            if not self.clock()-20 <= captured <= self.clock()+5:
                raise FollowError('Waiting for a fresh location', 422)
            value['role'] = 'host'
            value['updated'] = STAMP
            self.request('PUT', 'links/' + sid + '/participants/' + self.segment(self.auth.uid), value)
            return {'status': 'active'}
        uid = self.segment(self.auth.uid)
        if method == 'POST' and path == '/sessions':
            return self.create(uid, body or {})
        if method == 'POST' and path == '/join':
            return self.join(uid, (body or {}).get('key', ''))
        parts = path.strip('/').split('/')
        if len(parts) < 2 or parts[0] != 'sessions':
            raise FollowError('Unknown sharing action', 422)
        sid = self.segment(parts[1]); root = 'sessions/' + sid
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

    def call_function(self, name, data):
        endpoint = f'https://{self.functions_region}-{self.auth.project_id}.cloudfunctions.net/{name}'
        payload = json.dumps({'data': data}, allow_nan=False).encode()
        try:
            with urlopen(Request(endpoint, data=payload, headers={
                    'Authorization': 'Bearer ' + self.auth.token,
                    'Content-Type': 'application/json'}, method='POST'), timeout=20) as response:
                raw = response.read(262145)
                if len(raw) > 262144:
                    raise FollowError('Sharing response is too large')
                result = json.loads(raw)
                return result.get('result', result.get('data'))
        except HTTPError as error:
            try:
                detail = json.loads(error.read(8192)).get('error', {}).get('message', '')
            except Exception:
                detail = ''
            messages = {
                400: detail or 'Sharing details are invalid.',
                401: 'Sign-in expired. Try again.',
                403: 'Access denied. Check the PIN or session access.',
                404: 'Session ended or expired.',
                429: 'Too many attempts. Try again later.',
            }
            raise FollowError(messages.get(error.code, 'Firebase sharing service unavailable.'), error.code) from None
        except (URLError, OSError, ValueError):
            raise FollowError('Connection interrupted. Please try again.') from None

    def publish_pending_invite(self):
        if self.pending_invite:
            key, value = self.pending_invite
            self.request('PUT', 'invites/'+key, value)
            self.pending_invite = None

    def create(self, uid, body):
        minutes = body.get('minutes', 30)
        if body.get('consent') is not True or type(minutes) is not int or not 5 <= minutes <= 120:
            raise FollowError('Consent and a valid duration are required', 422)
        key = secrets.token_urlsafe(16)
        root = 'sessions/' + uid
        old = self.request('GET', root)
        expires = round((self.clock()+minutes*60)*1000)
        self.request('PUT', root, {'meta': {'created': STAMP, 'expires': expires}, 'secret': key})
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
            followers = [{'id': member, 'connected': value['seen'] > (self.clock()-20)*1000}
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
        if location:
            location = dict(location, updated=location['updated']/1000)
            if not 0 <= self.clock()-location['updated'] <= 20:
                location = None
        return {'id': sid, 'expires_at': meta['expires']/1000, 'status': 'active',
                'location': location, 'followers': followers,
                **({'key': data['secret']} if sid == uid else {})}
