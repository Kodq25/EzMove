"""Offline-aware no-login Circle and sponsored-pin API client for the app."""
import json
import logging
import math
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .services import secure_url

LOG = logging.getLogger(__name__)


class CircleError(RuntimeError):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


class CircleManager:
    def __init__(self, store, dispatch, backend_url, device_id, changed=lambda: None,
                 transport=urlopen, websocket_module=None, clock=time.monotonic):
        self.store, self.dispatch, self.device_id = store, dispatch, device_id
        self.base_url = secure_url(backend_url).rstrip('/')
        self.changed, self.transport, self.clock = changed, transport, clock
        self.executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix='circle-network')
        self.circles = store.circle_memberships()
        self.active_circle_id = store.get('active_circle_id')
        self.active_trip = store.get('circle_active_trip')
        self.last_location_sent = -float('inf')
        self.last_pin_request = -float('inf')
        self.last_poll = -float('inf')
        self.last_retry = -float('inf')
        self.pins = []
        self.connected = False
        self.seen_trip_alerts = set()
        self.closed = False
        self._inflight_location = False
        self._socket = None
        self._socket_thread = None
        try:
            if websocket_module is None:
                import websocket as websocket_module
            self.websocket_module = websocket_module
        except Exception:
            self.websocket_module = None

    def _request(self, method, path, body=None):
        data = json.dumps(body, allow_nan=False).encode('utf-8') if body is not None else None
        request = Request(self.base_url + path, data=data,
            headers={'Accept':'application/json', 'Content-Type':'application/json',
                     'X-Device-ID':self.device_id}, method=method)
        try:
            with self.transport(request, timeout=12) as response:
                raw = response.read(262145)
                if len(raw) > 262144:
                    raise CircleError('Circle server response was too large')
                return json.loads(raw)
        except HTTPError as error:
            messages = {403:'The PIN or circle access was rejected.',404:'Circle or trip has expired.',
                        409:'This device already joined the circle.',422:'Check the details and try again.',
                        429:'Too many attempts. Wait and try again.'}
            raise CircleError(messages.get(error.code, 'Circle service unavailable.'), error.code) from None
        except CircleError:
            raise
        except (URLError, TimeoutError, OSError, ValueError):
            raise CircleError('Internet connection unavailable. Circle changes will retry when connected.') from None

    def _run(self, work, callback=None, error=None):
        if self.closed:
            return None
        future = self.executor.submit(work)
        def finished(result):
            try:
                value = result.result()
                if callback:
                    self.dispatch(lambda: callback(value))
            except Exception as failure:
                LOG.info('Circle request failed: %s', failure)
                if error:
                    self.dispatch(lambda failure=failure: error(failure))
        future.add_done_callback(finished)
        return future

    def _save_membership(self, circle_id, name, pin, link, device_name):
        item = {'circle_id':circle_id,'name':name,'pin':pin,'link':link,
                'device_id':self.device_id,'device_name':device_name,'joined_at':time.time()}
        self.store.save_circle_membership(item)
        self.circles = self.store.circle_memberships()
        self.select_circle(circle_id)
        return item

    def create_circle(self, name, ttl_minutes=1440, device_name='This device',
                      phone_number=None, sms_opt_in=False, callback=None, error=None):
        def work():
            created = self._request('POST','/v1/circles/create',{
                'name':name,'creator_device_id':self.device_id,'ttl_minutes':ttl_minutes,
                'creator_device_name':device_name,'creator_phone_number':phone_number if sms_opt_in else None,
                'creator_sms_opt_in':bool(sms_opt_in)})
            return self._save_membership(created['circle_id'],name,created['pin'],created['link'],device_name)
        return self._run(work, callback, error)

    def join_circle(self, circle_id, pin, name='This device', phone_number=None,
                    sms_opt_in=False, callback=None, error=None):
        def work():
            result = self._request('POST','/v1/circles/join',{
                'circle_id':circle_id.strip(),'pin':pin.strip(),'device_id':self.device_id,
                'device_name':name,'phone_number':phone_number if sms_opt_in else None,
                'sms_opt_in':bool(sms_opt_in)})
            item = self._save_membership(circle_id.strip(),result.get('circle_name') or circle_id.strip(),pin.strip(),None,name)
            item['joined_at'] = result['joined_at']
            self.store.save_circle_membership(item)
            return item
        return self._run(work, callback, error)

    def select_circle(self, circle_id):
        if not any(item.get('circle_id') == circle_id for item in self.circles):
            raise CircleError('Join this circle on this device first.')
        self.active_circle_id = circle_id
        self.store.set('active_circle_id', circle_id)
        self._connect_socket()
        self.dispatch(self.changed)

    @property
    def active_circle(self):
        return next((item for item in self.circles if item.get('circle_id') == self.active_circle_id), None)

    def get_members(self, callback=None, error=None):
        circle = self.active_circle
        if not circle:
            return None
        path = '/v1/circles/' + circle['circle_id'] + '/members'
        return self._run(lambda:self._request('GET',path),callback,error)

    def get_trips(self, callback=None, error=None):
        circle = self.active_circle
        if not circle:
            return None
        path = '/v1/circles/' + circle['circle_id'] + '/trips'
        return self._run(lambda:self._request('GET',path),callback,error)

    def start_trip(self, destination, label='Destination', callback=None, error=None):
        circle = self.active_circle
        if not circle:
            if error: error(CircleError('Choose or join a circle first.'))
            return None
        path = '/v1/circles/' + circle['circle_id'] + '/trip/start'
        def work():
            trip = self._request('POST',path,{'device_id':self.device_id,
                'destination_lat':destination.latitude,'destination_lon':destination.longitude,
                'destination_label':label})
            self.active_trip = {'circle_id':circle['circle_id'],'trip_id':trip['id']}
            self.store.set('circle_active_trip',self.active_trip)
            return trip
        return self._run(work,callback,error)

    def cancel_trip(self, callback=None, error=None):
        trip = self.active_trip or self.store.get('circle_active_trip')
        if not trip:
            return None
        path = f"/v1/circles/{trip['circle_id']}/trip/cancel"
        def work():
            result = self._request('POST',path,{'device_id':self.device_id})
            self.active_trip = None
            self.store.set('circle_active_trip',None)
            return result
        return self._run(work,callback,error)

    def send_sos(self, latitude, longitude, accuracy, message='I need help', callback=None, error=None):
        circle = self.active_circle
        if not circle:
            if error: error(CircleError('Choose or join a circle before sending SOS.'))
            return None
        body = {'device_id':self.device_id,'latitude':latitude,'longitude':longitude,
                'accuracy':accuracy,'message':message,'client_event_id':uuid.uuid4().hex}
        path = f"/v1/circles/{circle['circle_id']}/sos"
        def work():
            try:
                return self._request('POST',path,body)
            except CircleError as failure:
                if failure.status in (0,429,500,502,503,504):
                    body['_expires_at'] = time.time() + 300
                    self.store.queue_circle_action('sos',circle['circle_id'],body,
                        dedupe_key='sos:'+body['client_event_id'],expires_at=body['_expires_at'])
                    return {'status':'queued','sms_sent':False,'message':'No connection. SOS is queued and will retry for up to five minutes.'}
                raise
        return self._run(work,callback,error)

    def get_active_sos(self, callback=None, error=None):
        circle = self.active_circle
        if not circle:
            return None
        path = '/v1/circles/' + circle['circle_id'] + '/sos/active'
        return self._run(lambda:self._request('GET',path),callback,error)

    def acknowledge_sos(self, sos_id, callback=None, error=None):
        circle = self.active_circle
        if not circle:
            return None
        path = f"/v1/circles/{circle['circle_id']}/sos/{sos_id}/ack"
        return self._run(lambda:self._request('POST',path,{}),callback,error)

    def on_location(self, fix, off_route=False, route=None):
        now = self.clock()
        trip = self.active_trip or self.store.get('circle_active_trip')
        if trip and now - self.last_location_sent >= 10 and not self._inflight_location:
            self.last_location_sent = now
            body = {'device_id':self.device_id,'latitude':fix.point.latitude,
                    'longitude':fix.point.longitude,'timestamp':time.time(),'off_route':bool(off_route)}
            self._inflight_location = True
            def work():
                try:
                    result = self._request('POST',f"/v1/circles/{trip['circle_id']}/trip/location",body)
                    if result.get('status') == 'arrived':
                        self.active_trip = None
                        self.store.set('circle_active_trip',None)
                    return result
                except CircleError as failure:
                    if failure.status in (0,429,500,502,503,504):
                        key = 'trip-location:'+trip['circle_id']+':'+self.device_id
                        self.store.queue_circle_action('trip_location',trip['circle_id'],body,
                            dedupe_key=key,expires_at=time.time()+120)
                        return {'queued':True}
                    raise
                finally:
                    self._inflight_location = False
            self._run(work,error=lambda failure:LOG.info('Trip update: %s',failure))
        if route and now - self.last_pin_request >= 45:
            self.last_pin_request = now
            self.nearby_pins(route,fix.point)
        if now - self.last_retry >= 15:
            self.last_retry = now
            self.retry_outbox()

    def retry_outbox(self):
        if self.closed:
            return
        def work():
            for identifier, kind, circle_id, body, expires_at in self.store.pending_circle_actions():
                if expires_at and expires_at <= time.time():
                    self.store.acknowledge_circle_action(identifier)
                    if kind == 'sos':
                        self.dispatch(lambda:self.changed({'type':'sos_delivery_failed',
                            'message':'An offline SOS expired before it could be sent. Send it again if help is still needed.'}))
                    continue
                self.store.retry_circle_action(identifier)
                payload = {key:value for key,value in body.items() if key != '_expires_at'}
                path = f'/v1/circles/{circle_id}/sos' if kind == 'sos' else f'/v1/circles/{circle_id}/trip/location'
                try:
                    self._request('POST',path,payload)
                    self.store.acknowledge_circle_action(identifier)
                except CircleError:
                    break
        self._run(work)

    def nearby_pins(self, route_points, current_point, callback=None):
        points = list(route_points)
        if len(points) > 200:
            stride = max(1, math.ceil(len(points) / 200))
            points = points[::stride]
            if route_points[-1] != points[-1]: points.append(route_points[-1])
        geometry = ';'.join(f'{p.latitude:.6f},{p.longitude:.6f}' for p in points)
        query = urlencode({'lat':current_point.latitude,'lon':current_point.longitude,
                           'radius_meters':500,'route_polyline':geometry})
        def received(result):
            self.pins = result.get('pins',[])
            if callback: callback(self.pins)
            self.changed()
        return self._run(lambda:self._request('GET','/v1/pins/nearby?'+query),received,
                         lambda failure:LOG.debug('Sponsored pins unavailable: %s',failure))

    def record_impression(self, pin_id, detoured=False):
        return self._run(lambda:self._request('POST',f'/v1/pins/{pin_id}/impression',
            {'device_id':self.device_id,'detoured':bool(detoured)}))

    def claim_pin(self, details, callback=None, error=None):
        return self._run(lambda:self._request('POST','/v1/pins/claim',details),callback,error)

    def manage_pin(self, pin_id, details, callback=None, error=None):
        return self._run(lambda:self._request('POST',f'/v1/pins/{pin_id}/manage',details),callback,error)

    def _connect_socket(self):
        if not self.websocket_module or not self.active_circle_id or self.closed:
            return
        if self._socket:
            try: self._socket.close()
            except Exception: pass
        ws_base = 'wss://' + self.base_url.split('://',1)[1]
        circle_id = self.active_circle_id
        def opened(_socket):
            self.connected = True
            self.dispatch(self.changed)
        def closed(_socket, *_args):
            self.connected = False
            self.dispatch(self.changed)
        def message(_socket, data):
            try:
                event = json.loads(data)
                if event.get('type') not in ('ping','connected'):
                    self.dispatch(lambda:self.changed(event))
            except (ValueError, TypeError):
                LOG.debug('Ignored invalid circle websocket event')
        self._socket = self.websocket_module.WebSocketApp(
            f'{ws_base}/v1/circles/ws/{circle_id}',on_open=opened,on_message=message,on_close=closed)
        self._socket_thread = threading.Thread(target=self._socket.run_forever,
            kwargs={'ping_interval':20,'ping_timeout':10},daemon=True,name='circle-websocket')
        self._socket_thread.start()

    def poll(self, _dt=0):
        if self.closed:
            return
        now=self.clock()
        if now-self.last_retry>=15:
            self.last_retry=now
            self.retry_outbox()
        if not self.active_circle:
            return
        if not self.connected and now-self.last_poll >= 20:
            self.last_poll = self.clock()
            def got_sos(result):
                for event in result.get('events',[]):
                    self.changed(event)
                self.changed()
            self.get_active_sos(callback=got_sos)
            def got_trips(result):
                for trip in result.get('trips',[]):
                    key=trip['id']
                    if trip['status']=='arrived' and (key,'arrived') not in self.seen_trip_alerts:
                        self.seen_trip_alerts.add((key,'arrived'))
                        self.changed({'type':'trip_arrived','device_id':trip['device_id'],
                            'device_name':trip['device_name'],'destination_label':trip['destination']['label']})
                    if trip.get('stopped_alerted') and (key,'stopped') not in self.seen_trip_alerts:
                        self.seen_trip_alerts.add((key,'stopped'))
                        self.changed({'type':'trip_stalled','device_id':trip['device_id'],'device_name':trip['device_name']})
                    if trip.get('off_route_alerted') and (key,'off_route') not in self.seen_trip_alerts:
                        self.seen_trip_alerts.add((key,'off_route'))
                        self.changed({'type':'off_route','device_id':trip['device_id'],'device_name':trip['device_name']})
            self.get_trips(callback=got_trips)
        if self.websocket_module and self._socket and not self.connected:
            if not self._socket_thread or not self._socket_thread.is_alive():
                self._connect_socket()

    def pause(self):
        if self._socket:
            try: self._socket.close()
            except Exception: pass
        self.connected = False

    def resume(self):
        self._connect_socket()
        self.retry_outbox()

    def close(self):
        self.closed = True
        if self._socket:
            try: self._socket.close()
            except Exception: pass
        self.executor.shutdown(wait=False,cancel_futures=True)
