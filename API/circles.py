"""No-login family/road-trip circles and sponsored route pins."""
import asyncio
import math
import os
import threading
import time
from urllib.parse import quote

from fastapi import APIRouter, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from PythonApp.navapp.models import Point


class CreateCircle(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=64)
    creator_device_id: str = Field(min_length=16, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    ttl_minutes: int = Field(default=1440, ge=15, le=10080)
    creator_device_name: str | None = Field(default=None, max_length=48)
    creator_phone_number: str | None = Field(default=None, max_length=16)
    creator_sms_opt_in: bool = False

    @model_validator(mode='after')
    def validate_sms_consent(self):
        if self.creator_sms_opt_in:
            phone = self.creator_phone_number or ''
            if not phone.startswith('+') or not phone[1:].isdigit() or phone[1:2] == '0' or not 8 <= len(phone[1:]) <= 15:
                raise ValueError('Enter an E.164 phone number to opt in to SMS')
        return self


class JoinCircle(BaseModel):
    model_config = ConfigDict(extra='forbid')
    circle_id: str = Field(min_length=32, max_length=64, pattern=r'^circ_[A-Za-z0-9_-]+$')
    pin: str = Field(min_length=4, max_length=4, pattern=r'^[0-9]{4}$')
    device_id: str = Field(min_length=16, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    device_name: str | None = Field(default=None, max_length=48)
    phone_number: str | None = Field(default=None, max_length=16)
    sms_opt_in: bool = False

    @model_validator(mode='after')
    def validate_sms_consent(self):
        if self.sms_opt_in:
            if not self.phone_number or not self.phone_number.startswith('+') or not self.phone_number[1:].isdigit() or self.phone_number[1:2] == '0':
                raise ValueError('Enter an E.164 phone number to opt in to SMS')
            if not 8 <= len(self.phone_number[1:]) <= 15:
                raise ValueError('Enter a valid E.164 phone number')
        return self


class TripStart(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    device_id: str = Field(min_length=16, max_length=64)
    destination_lat: float = Field(ge=-90, le=90)
    destination_lon: float = Field(ge=-180, le=180)
    destination_label: str | None = Field(default=None, max_length=120)


class TripLocation(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    device_id: str = Field(min_length=16, max_length=64)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    timestamp: float
    off_route: bool = False


class SOSRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    device_id: str = Field(min_length=16, max_length=64)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy: float = Field(ge=0, le=1000)
    message: str = Field(default='I need help', min_length=1, max_length=160)
    client_event_id: str | None = Field(default=None, min_length=16, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')


class PinClaim(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    business_name: str = Field(min_length=1, max_length=100)
    contact_email: str = Field(min_length=3, max_length=254)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    category: str | None = Field(default=None, max_length=48)
    label: str | None = Field(default=None, max_length=100)
    detour_seconds: int | None = Field(default=None, ge=0, le=3600)

    @field_validator('contact_email')
    @classmethod
    def valid_email(cls, value):
        value = value.strip()
        if '@' not in value or value.startswith('@') or value.endswith('@') or len(value.split('@')[-1]) < 3:
            raise ValueError('Enter a valid contact email')
        return value


class PinManage(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    claim_pin: str = Field(pattern=r'^[0-9]{4}$')
    business_name: str | None = Field(default=None, min_length=1, max_length=100)
    contact_email: str | None = Field(default=None, min_length=3, max_length=254)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    category: str | None = Field(default=None, max_length=48)
    label: str | None = Field(default=None, max_length=100)
    detour_seconds: int | None = Field(default=None, ge=0, le=3600)
    is_active: bool | None = None


class PinImpression(BaseModel):
    model_config = ConfigDict(extra='forbid')
    device_id: str = Field(min_length=16, max_length=64)
    detoured: bool = False


class DeviceRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    device_id: str = Field(min_length=16, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')


class CircleHub:
    def __init__(self):
        self.connections = {}
        self.loop = None
        self.lock = threading.RLock()

    def publish(self, circle_id, event):
        loop = self.loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(lambda: asyncio.create_task(self._publish(circle_id, event)))

    async def _publish(self, circle_id, event):
        with self.lock:
            peers = tuple(self.connections.get(circle_id, ()))
        for websocket in peers:
            try:
                await websocket.send_json(event)
            except Exception:
                self.remove(circle_id, websocket)

    def remove(self, circle_id, websocket):
        with self.lock:
            peers = self.connections.get(circle_id)
            if peers:
                peers.discard(websocket)
                if not peers:
                    self.connections.pop(circle_id, None)


class CircleService:
    def __init__(self, store, sms_client, hub, app_link_domain=None):
        self.store, self.sms_client, self.hub = store, sms_client, hub
        # Use the configured public site; do not invent an unverified domain.
        self.app_link_domain = (app_link_domain or os.environ.get('APP_LINK_DOMAIN')
                                or os.environ.get('NAVAPI_VERCEL_URL', '')).strip().rstrip('/')

    def create(self, body, ip):
        result = self.store.create_circle(body.name, body.creator_device_id, body.ttl_minutes, ip,
            body.creator_device_name, body.creator_phone_number, body.creator_sms_opt_in)
        result['link'] = (self.app_link_domain + '/circle/' + quote(result['circle_id'], safe='')
                          if self.app_link_domain else None)
        return result

    def emit(self, event):
        # In-app delivery should not wait on the SMS provider.
        self.hub.publish(event['circle_id'], dict(event))
        sent = 0
        for _device_id, device_name, phone in self.store.sms_recipients(event['circle_id']):
            message = self._message(event, device_name)
            log_id = self.store.begin_sms(event['circle_id'], event['type'], phone)
            if not log_id:
                continue
            try:
                result = self.sms_client.send_sms(phone, message)
                self.store.finish_sms(log_id, 'sent', result.get('message_id'))
                sent += 1
            except Exception:
                self.store.finish_sms(log_id, 'failed')
        if event['type'] == 'sos' and event.get('id'):
            self.store.mark_sos_sms(event['id'], sent > 0)
            event['sms_sent'] = sent > 0
            self.hub.publish(event['circle_id'], dict(event))
        return sent

    @staticmethod
    def _message(event, recipient_name):
        kind = event['type']
        if kind == 'trip_arrived':
            return f"{event['device_name']} has arrived at {event['destination_label']}."
        if kind == 'trip_stalled':
            return f"{event['device_name']} has been stationary for 20 minutes during a trip to {event['destination_label']}."
        if kind == 'off_route':
            return f"{event['device_name']} may be off route to {event['destination_label']}. Please check in."
        location = f"https://maps.google.com/?q={event['latitude']:.6f},{event['longitude']:.6f}"
        stamp = time.strftime('%H:%M UTC', time.gmtime(event['timestamp']))
        return f"SOS from {event['device_name']}: {event['message'][:60]}. Location {location}. {stamp}."[:240]

    def check_stalled(self):
        for event in self.store.stalled_trips():
            self.emit(event)

    def send_sos(self, body, circle_id):
        event, _recipients, created = self.store.create_sos(circle_id, body.device_id,
            body.latitude, body.longitude, body.accuracy, body.message, body.client_event_id)
        if created:
            self.emit(event)
        return event


def _route_points(value, lat=None, lon=None):
    if not value:
        if lat is None or lon is None:
            raise HTTPException(422, 'Provide route_polyline or lat and lon')
        return [Point(lat, lon)]
    if len(value) > 12000:
        raise HTTPException(422, 'Route geometry is too large')
    try:
        pairs = value.split(';')
        if len(pairs) < 2 or len(pairs) > 250:
            raise ValueError
        points = []
        for pair in pairs:
            latitude, longitude = map(float, pair.split(','))
            points.append(Point(latitude, longitude))
        return points
    except (TypeError, ValueError):
        raise HTTPException(422, 'route_polyline must use lat,lon;lat,lon coordinates') from None


def circle_router(get_service):
    router = APIRouter()
    hub = None

    def service():
        nonlocal hub
        result = get_service()
        hub = result.hub
        return result

    @router.post('/v1/circles/create', status_code=201)
    def create_circle(body: CreateCircle, request: Request):
        return service().create(body, request.client.host if request.client else 'unknown')

    @router.post('/v1/circles/join', status_code=201)
    def join_circle(body: JoinCircle, request: Request):
        result = service().store.join_circle(body.circle_id, body.pin, body.device_id,
            body.device_name, body.phone_number, body.sms_opt_in,
            request.client.host if request.client else 'unknown')
        service().hub.publish(body.circle_id, {'type':'member_joined','circle_id':body.circle_id,
            'device_id':body.device_id,'device_name':body.device_name or 'A circle member',
            'timestamp':time.time()})
        return result

    @router.get('/v1/circles/{circle_id}/members')
    def members(circle_id: str, device_id: str = Header(min_length=16, max_length=64, alias='X-Device-ID')):
        return {'circle_id':circle_id,'members':service().store.members(circle_id, device_id)}

    @router.post('/v1/circles/{circle_id}/trip/start', status_code=201)
    def start_trip(circle_id: str, body: TripStart):
        return service().store.start_trip(circle_id, body.device_id, body.destination_lat,
            body.destination_lon, body.destination_label)

    @router.post('/v1/circles/{circle_id}/trip/cancel')
    def cancel_trip(circle_id: str, body: DeviceRequest):
        return service().store.cancel_trip(circle_id, body.device_id)

    @router.post('/v1/circles/{circle_id}/trip/location')
    def trip_location(circle_id: str, body: TripLocation):
        result = service().store.update_trip_location(circle_id, body.device_id, body.latitude,
            body.longitude, body.timestamp, body.off_route)
        for event in result['events']:
            service().emit(event)
        return {'status':result['status'],'last_movement_at':result['last_movement_at']}

    @router.get('/v1/circles/{circle_id}/trips')
    def trips(circle_id: str, device_id: str = Header(min_length=16, max_length=64, alias='X-Device-ID')):
        return service().store.trips(circle_id, device_id)

    @router.post('/v1/circles/{circle_id}/sos', status_code=201)
    def sos(circle_id: str, body: SOSRequest):
        event = service().send_sos(body, circle_id)
        return {'sos_id':event['id'],'status':'sent','sms_sent':event['sms_sent'],
                'notified_member_ids':service().store.member_ids(circle_id),
                'event':event}

    @router.get('/v1/circles/{circle_id}/sos/active')
    def active_sos(circle_id: str, device_id: str = Header(min_length=16, max_length=64, alias='X-Device-ID')):
        return {'events':service().store.active_sos(circle_id, device_id)}

    @router.post('/v1/circles/{circle_id}/sos/{sos_id}/ack')
    def acknowledge_sos(circle_id: str, sos_id: str, device_id: str = Header(min_length=16, max_length=64, alias='X-Device-ID')):
        result=service().store.acknowledge_sos(circle_id, sos_id, device_id)
        service().hub.publish(circle_id, {'type':'sos_acknowledged','sos_id':sos_id,
            'device_id':device_id,'timestamp':time.time()})
        return result

    @router.websocket('/v1/circles/ws/{circle_id}')
    async def circle_socket(websocket: WebSocket, circle_id: str):
        current = service()
        try:
            current.store._circle(circle_id)
            await websocket.accept()
            current.hub.loop = asyncio.get_running_loop()
            with current.hub.lock:
                current.hub.connections.setdefault(circle_id, set()).add(websocket)
            await websocket.send_json({'type':'connected','circle_id':circle_id})
            while True:
                try:
                    await asyncio.wait_for(websocket.receive_text(), timeout=35)
                except asyncio.TimeoutError:
                    await websocket.send_json({'type':'ping','timestamp':time.time()})
        except (WebSocketDisconnect, HTTPException):
            try: await websocket.close(code=1008)
            except Exception: pass
        finally:
            if hub:
                hub.remove(circle_id, websocket)

    @router.post('/v1/pins/claim', status_code=201)
    def claim_pin(body: PinClaim, request: Request):
        result = service().store.create_pin(body.business_name, body.contact_email, body.latitude,
            body.longitude, body.category, body.label, body.detour_seconds,
            request.client.host if request.client else 'unknown')
        domain = (os.environ.get('APP_LINK_DOMAIN') or os.environ.get('NAVAPI_VERCEL_URL', '')).strip().rstrip('/')
        result['manage_link'] = domain + '/pin/' + quote(result['pin_id'], safe='') if domain else None
        result['expires_at'] = None
        return result

    @router.post('/v1/pins/{pin_id}/manage')
    def manage_pin(pin_id: str, body: PinManage, request: Request):
        updates = body.model_dump(exclude_unset=True)
        claim_pin = updates.pop('claim_pin')
        return {'pin':service().store.manage_pin(pin_id, claim_pin, updates,
            request.client.host if request.client else 'unknown')}

    @router.get('/v1/pins/nearby')
    def nearby_pins(lat: float | None = Query(default=None, ge=-90, le=90),
                    lon: float | None = Query(default=None, ge=-180, le=180),
                    radius_meters: float = Query(default=500, ge=1, le=50000),
                    route_polyline: str | None = Query(default=None, max_length=12000)):
        points = _route_points(route_polyline, lat, lon)
        return {'pins':service().store.nearby_pins(points, radius_meters)}

    @router.post('/v1/pins/{pin_id}/impression')
    def pin_impression(pin_id: str, body: PinImpression):
        return service().store.impression(pin_id, body.device_id, body.detoured)

    return router
