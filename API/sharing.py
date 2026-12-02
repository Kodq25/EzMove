"""Firebase-authenticated live sharing endpoints, separate from service API keys."""
import os
import asyncio
import secrets
import threading
import time
from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field, ConfigDict


class LinkDestination(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    latitude:float=Field(ge=-90,le=90)
    longitude:float=Field(ge=-180,le=180)


class CreateLink(BaseModel):
    model_config=ConfigDict(extra='forbid')
    destination:LinkDestination
    minutes:int=Field(default=30,ge=5,le=120)


class VerifyLink(BaseModel):
    model_config=ConfigDict(extra='forbid')
    session_id:str=Field(min_length=32,max_length=64,pattern=r'^[A-Za-z0-9_-]+$')
    pin:str=Field(min_length=4,max_length=4,pattern=r'^[0-9]{4}$')


class LinkLocation(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    session_id:str=Field(min_length=32,max_length=64,pattern=r'^[A-Za-z0-9_-]+$')
    access_token:str=Field(min_length=32,max_length=128)
    participant_id:str=Field(min_length=12,max_length=64,pattern=r'^web_[A-Za-z0-9_-]{8,60}$')
    latitude:float=Field(ge=-90,le=90)
    longitude:float=Field(ge=-180,le=180)
    accuracy:float=Field(ge=0)
    timestamp:float


class HostLinkLocation(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    session_id:str=Field(min_length=32,max_length=64,pattern=r'^[A-Za-z0-9_-]+$')
    latitude:float=Field(ge=-90,le=90)
    longitude:float=Field(ge=-180,le=180)
    accuracy:float=Field(ge=0,le=50)
    timestamp:float


class LinkBroadcasts:
    def __init__(self):
        self.connections={}
        self.last_sent={}
        self.loop=None
        self.lock=threading.RLock()

    async def add(self, sid, websocket):
        self.loop=asyncio.get_running_loop()
        with self.lock: self.connections.setdefault(sid,set()).add(websocket)

    def remove(self,sid,websocket):
        with self.lock:
            group=self.connections.get(sid)
            if group:
                group.discard(websocket)
                if not group: self.connections.pop(sid,None)

    def publish(self,sid,store):
        loop=self.loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(lambda:asyncio.create_task(self._publish(sid,store)))

    async def _publish(self,sid,store):
        try:
            state=store.link_snapshot(sid)
        except HTTPException:
            state={'session_id':sid,'status':'ended'}
        now=time.monotonic()
        if state['status']=='active' and now-self.last_sent.get(sid,0)<2: return
        self.last_sent[sid]=now
        message={'type':'locations','session_id':sid,'status':state['status'],
                 'destination':state.get('destination'),'participants':state.get('participants',[])}
        with self.lock: sockets=list(self.connections.get(sid,()))
        for websocket in sockets:
            try:
                await websocket.send_json(message)
                if state['status']=='ended':
                    await websocket.close(code=1008)
                    self.remove(sid,websocket)
            except Exception: self.remove(sid,websocket)

    async def endpoint(self,websocket:WebSocket,sid,token,store):
        try:
            state=store.link_session(sid,token)
            await websocket.accept(); await self.add(sid,websocket)
            await websocket.send_json({'type':'locations','session_id':sid,'status':state['status'],
                'destination':state['destination'],'participants':state['participants']})
            while True:
                try:
                    await asyncio.wait_for(websocket.receive_text(),timeout=30)
                except asyncio.TimeoutError:
                    await websocket.send_json({'type':'ping'})
                    try: await asyncio.wait_for(websocket.receive_text(),timeout=30)
                    except asyncio.TimeoutError:
                        await websocket.close(code=1001); break
        except (WebSocketDisconnect,HTTPException):
            try: await websocket.close(code=1008)
            except Exception: pass
        finally: self.remove(sid,websocket)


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
    broadcasts=LinkBroadcasts()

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

    @router.post('/link')
    def create_link(body:CreateLink,uid=Depends(user)):
        store=store_getter()
        pin=f'{secrets.randbelow(10000):04d}'
        data=store.create_link_session(uid,body.destination.latitude,body.destination.longitude,body.minutes,pin)
        domain=os.environ.get('NAVAPI_VERCEL_URL','VERCEL_DOMAIN_PLACEHOLDER').strip().rstrip('/') or 'VERCEL_DOMAIN_PLACEHOLDER'
        if domain=='VERCEL_DOMAIN_PLACEHOLDER': link=f'https://VERCEL_DOMAIN_PLACEHOLDER/join/{data["session_id"]}'
        else:
            if domain.startswith('http://'): domain=domain[7:]
            elif domain.startswith('https://'): domain=domain[8:]
            link='https://'+domain+'/join/'+data['session_id']
        return {**data,'pin':pin,'link':link}

    @router.post('/verify-pin')
    def verify_pin(body:VerifyLink,request:Request):
        store=store_getter(); ip=request.client.host if request.client else 'unknown'
        return store.verify_pin(body.session_id,body.pin,ip)

    @router.get('/session/{session_id}')
    def link_state(session_id:str,access_token:str=Query(min_length=32,max_length=128)):
        return store_getter().link_session(session_id,access_token)

    @router.post('/web/location')
    def web_location(body:LinkLocation,request:Request):
        store=store_getter(); ip=request.client.host if request.client else 'unknown'
        store.authorize_link(body.session_id,body.access_token)
        store.link_limit('web:'+ip+':'+body.session_id,30)
        now=store.clock()
        if body.accuracy>50 or body.timestamp<now-20 or body.timestamp>now+5:
            raise HTTPException(422,'Location fix is stale or too inaccurate')
        participants=store.get_participants(body.session_id)
        if not any(p['id']==body.participant_id for p in participants) and len(participants)>=20:
            raise HTTPException(409,'Session participant limit reached')
        store.upsert_participant(body.session_id,body.participant_id,'follower',body.latitude,
                                 body.longitude,body.accuracy,body.timestamp)
        broadcasts.publish(body.session_id,store)
        return {'status':'ok'}

    @router.post('/internal/host-location')
    def host_location(body:HostLinkLocation,uid=Depends(user)):
        now=store_getter().clock()
        if body.timestamp<now-20 or body.timestamp>now+5:
            raise HTTPException(422,'Location fix is stale')
        store=store_getter()
        store.update_link_host(body.session_id,uid,body.latitude,body.longitude,body.accuracy,body.timestamp)
        broadcasts.publish(body.session_id,store)
        return {'status':'ok'}

    @router.put('/session/{session_id}/destination')
    def update_link_destination(session_id:str,body:LinkDestination,uid=Depends(user)):
        store=store_getter()
        store.update_link_destination(session_id,uid,body.latitude,body.longitude)
        broadcasts.publish(session_id,store)
        return {'status':'updated'}

    @router.delete('/session/{session_id}')
    def delete_link(session_id:str,uid=Depends(user)):
        store=store_getter()
        with store.lock:
            row=store.db.execute('SELECT host_uid FROM link_sessions WHERE id=?',(session_id,)).fetchone()
        if not row: raise HTTPException(404,'Session expired or not found')
        if row['host_uid']!=uid: raise HTTPException(403,'Not the session host')
        store.delete_link_session(session_id)
        broadcasts.publish(session_id,store)
        return {'status':'ended'}

    @router.websocket('/ws/{session_id}')
    async def link_ws(websocket:WebSocket,session_id:str,access_token:str=Query(default='')):
        await broadcasts.endpoint(websocket,session_id,access_token,store_getter())

    return router
