"""Authenticated Follow Me transport; never embeds the server API key."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from .services import secure_url


class FollowError(RuntimeError):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status=status


class FollowClient:
    def __init__(self, base_url, auth):
        self.url=secure_url(base_url)+'/v1/follow'
        self.auth=auth

    def call(self, method, path, body=None):
        # Wake a sleeping free host before sending a session mutation.
        # Never retry POST automatically: a timed-out request may have succeeded.
        if method == 'POST' and path in ('/sessions', '/join', '/link'):
            try:
                with urlopen(self.url.removesuffix('/v1/follow')+'/health', timeout=90) as response:
                    if json.loads(response.read(4096)).get('status') != 'ok':
                        raise ValueError('Service not ready')
            except (URLError, OSError, ValueError):
                raise FollowError('Sharing service is waking up. Please try again.') from None
        self.auth.authenticate()
        headers={'Authorization':'Bearer '+self.auth.token,'Content-Type':'application/json'}
        data=json.dumps(body,allow_nan=False).encode() if body is not None else None
        try:
            with urlopen(Request(self.url+path,data=data,headers=headers,method=method),timeout=8) as response:
                raw=response.read(262145)
                if len(raw)>262144: raise FollowError('Sharing response is too large')
                return json.loads(raw)
        except HTTPError as error:
            message={401:'Sign-in expired. Try again.',403:'Access revoked.',404:'Session ended or expired.',
                     409:'Unable to join this session.',422:'Location or key is invalid.',429:'Too many attempts. Wait a minute.'}.get(error.code,'Sharing service unavailable.')
            raise FollowError(message,error.code) from None
        except (URLError,OSError,ValueError):
            raise FollowError('Connection interrupted. Retrying…') from None
