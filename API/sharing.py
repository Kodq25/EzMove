"""Firebase-authenticated live sharing endpoints, separate from service API keys."""
import os
import threading
import time
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field, ConfigDict


class FirebaseVerifier:
    def __init__(self, project):
        self.project=project
        self.lock=threading.Lock()
        self.transport=None

    def __call__(self, token):
        if not self.project:
            raise HTTPException(503,'Follow Me authentication is not configured')
        from google.oauth2 import id_token
        from google.auth.transport.requests import Request as GoogleRequest
        from cachecontrol import CacheControl
        import requests
        with self.lock:
            if self.transport is None:
                delegate=GoogleRequest(session=CacheControl(requests.Session()))
                self.transport=lambda *a, **kw: delegate(*a, **dict(kw,timeout=10))
            try:
                claims=id_token.verify_firebase_token(token,self.transport,audience=self.project)
                uid=claims.get('sub')
                if (claims.get('iss')!='https://securetoken.google.com/'+self.project
                        or not isinstance(uid,str) or not 1<=len(uid)<=128
                        or claims.get('auth_time',float('inf'))>time.time()):
                    raise ValueError('Invalid claims')
                return uid
            except (ValueError, requests.RequestException):
                raise HTTPException(401,'Invalid or expired identity token') from None
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(503,'Identity verification temporarily unavailable') from None


class CreateSession(BaseModel):
    model_config=ConfigDict(extra='forbid')
    consent: bool
    minutes: int=Field(default=30,ge=5,le=120)


class JoinSession(BaseModel):
    model_config=ConfigDict(extra='forbid')
    key: str=Field(min_length=22,max_length=22,pattern=r'^[A-Za-z0-9_-]+$')


class LiveFix(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    latitude: float=Field(ge=-90,le=90)
    longitude: float=Field(ge=-180,le=180)
    accuracy: float=Field(ge=0,le=50)
    captured_at: float


def sharing_router(store_getter, verifier=None):
    router=APIRouter(prefix='/v1/follow',tags=['Follow Me'])
    bearer=HTTPBearer(auto_error=False)
    verify=verifier or FirebaseVerifier(os.environ.get('NAVAPI_FIREBASE_PROJECT',''))

    def user(request:Request,credentials:HTTPAuthorizationCredentials|None=Depends(bearer)):
        store=store_getter()
        store.limit(request.client.host if request.client else 'unknown','auth-ip',300)
        if not credentials or len(credentials.credentials)>8192:
            raise HTTPException(401,'Firebase sign-in required',headers={'WWW-Authenticate':'Bearer'})
        uid=verify(credentials.credentials)
        store.limit(uid,'requests',90)
        return uid

    @router.post('/sessions')
    def create(body:CreateSession,uid=Depends(user)):
        if not body.consent: raise HTTPException(422,'Explicit location-sharing consent is required')
        return store_getter().create(uid,body.minutes)

    @router.post('/join')
    def join(body:JoinSession,uid=Depends(user)):
        return store_getter().join(uid,body.key)

    @router.get('/sessions/{sid}')
    def read(sid:str,uid=Depends(user)):
        return store_getter().read(sid,uid)

    @router.put('/sessions/{sid}/location')
    def update(sid:str,body:LiveFix,uid=Depends(user)):
        return store_getter().update(sid,uid,body.model_dump())

    @router.delete('/sessions/{sid}')
    def stop(sid:str,uid=Depends(user)):
        return store_getter().stop(sid,uid)

    @router.delete('/sessions/{sid}/location')
    def pause(sid:str,uid=Depends(user)):
        return store_getter().pause(sid,uid)

    @router.delete('/sessions/{sid}/membership')
    def leave(sid:str,uid=Depends(user)):
        return store_getter().leave(sid,uid)

    @router.delete('/sessions/{sid}/followers/{follower}')
    def revoke(sid:str,follower:str,uid=Depends(user)):
        return store_getter().revoke(sid,uid,follower)

    return router
