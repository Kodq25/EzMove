"""Standalone navigation HTTP API. Run from the repository root."""
import asyncio
import calendar
from pathlib import Path
import hmac
import os
import re
import threading
import time
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Security
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict, Field, field_validator
from PythonApp.navapp.models import Point
from PythonApp.navapp.services import Geocoder, RoutingService, ServiceError, request_json


class Coordinate(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)

    def point(self):
        return Point(self.latitude, self.longitude)


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    origin: Coordinate
    destination: Coordinate


class Geometry(BaseModel):
    type: Literal['LineString'] = 'LineString'
    coordinates: list[tuple[float, float]]


class RouteResponse(BaseModel):
    distance_meters: float
    duration_seconds: float
    geometry: Geometry
    selection: str = 'shortest_returned_alternative'
    attribution: str = '© OpenStreetMap contributors; routing by configured OSRM provider'


class LookupResponse(Coordinate):
    query: str
    attribution: str = '© OpenStreetMap contributors'


class ReverseResponse(Coordinate):
    name: str
    attribution: str = '© OpenStreetMap contributors'


class CustomerCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=200)
    contact_email: str = Field(min_length=3, max_length=254)
    tier: str = Field(default='free', min_length=1, max_length=40)

    @field_validator('contact_email')
    @classmethod
    def valid_email(cls, value):
        value = value.strip()
        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', value):
            raise ValueError('Enter a valid contact email')
        return value


class CustomerUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str | None = Field(default=None, min_length=1, max_length=200)
    contact_email: str | None = Field(default=None, min_length=3, max_length=254)
    tier: str | None = Field(default=None, min_length=1, max_length=40)
    is_active: bool | None = None

    @field_validator('contact_email')
    @classmethod
    def valid_email(cls, value):
        if value is not None:
            value = value.strip()
            if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', value):
                raise ValueError('Enter a valid contact email')
        return value


class Cache:
    """Bounded process-local cache; no device records or location logs."""
    def __init__(self):
        self.items = OrderedDict()
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            record = self.items.get(key)
            if record and record[0] > time.monotonic():
                self.items.move_to_end(key)
                return record[1]
            self.items.pop(key, None)

    def set(self, key, value):
        with self.lock:
            self.items[key] = (time.monotonic() + 3600, value)
            self.items.move_to_end(key)
            while len(self.items) > 1000:
                self.items.popitem(last=False)


def create_app(*, api_key=None, router=None, geocoder=None, rate_limit=60, sharing_store=None,
               identity_verifier=None, api_store=None, admin_api_key=None, circle_store=None,
               sms_client=None):
    key = api_key if api_key is not None else os.environ.get('NAVAPI_KEY', '')
    admin_key = admin_api_key if admin_api_key is not None else os.environ.get('ADMIN_API_KEY', '')
    @asynccontextmanager
    async def lifespan(app):
        if len(key) < 32:
            raise RuntimeError('Set NAVAPI_KEY to a random secret of at least 32 characters')
        from .sharing_store import SharingStore
        default_db='/tmp/sharing.db' if os.environ.get('VERCEL') else 'API/data/sharing.db'
        path=Path(os.environ.get('NAVAPI_SHARING_DB', default_db))
        if sharing_store is None:
            path.parent.mkdir(parents=True,exist_ok=True)
        app.state.sharing=sharing_store or SharingStore(path)
        from .api_store import APIStore
        api_path=Path(os.environ.get('NAVAPI_DATABASE', str(path)))
        if api_store is None:
            api_path.parent.mkdir(parents=True,exist_ok=True)
        app.state.api_store=api_store or APIStore(api_path)
        from .circle_store import CircleStore
        circle_path=Path(os.environ.get('NAVAPI_CIRCLES_DB', str(api_path)))
        if circle_store is None:
            circle_path.parent.mkdir(parents=True,exist_ok=True)
        app.state.circle_store=circle_store or CircleStore(circle_path)
        from .circles import CircleHub, CircleService
        from .mnotify import MNotifyClient
        hub=CircleHub()
        app.state.circle_service=CircleService(app.state.circle_store, sms_client or MNotifyClient(), hub)
        async def cleanup():
            while True:
                await asyncio.to_thread(app.state.sharing.cleanup)
                await asyncio.to_thread(app.state.api_store.cleanup)
                await asyncio.to_thread(app.state.circle_store.cleanup)
                await asyncio.to_thread(app.state.circle_service.check_stalled)
                await asyncio.sleep(10)
        task=asyncio.create_task(cleanup())
        try:
            yield
        finally:
            task.cancel()
            try: await task
            except asyncio.CancelledError: pass
            if sharing_store is None: app.state.sharing.close()
            if api_store is None: app.state.api_store.close()
            if circle_store is None: app.state.circle_store.close()

    app = FastAPI(title='EzMove Navigation API', version='0.1.0', lifespan=lifespan,
                  description='Driving routes and place lookup. Coordinates use WGS84. No live traffic estimates.')
    origins=[value.strip().rstrip('/') for value in os.environ.get('NAVAPI_CORS_ORIGINS','').split(',') if value.strip()]
    vercel_origin=os.environ.get('NAVAPI_VERCEL_URL','').strip().rstrip('/')
    if vercel_origin and vercel_origin not in origins:
        origins.append(vercel_origin)
    if origins:
        app.add_middleware(CORSMiddleware,allow_origins=origins,allow_methods=['GET','POST','PUT','DELETE'],
                           allow_headers=['Authorization','Content-Type','X-API-Key','X-Admin-API-Key','X-Device-ID'],allow_credentials=False)
    @app.middleware('http')
    async def private_sharing(request, call_next):
        started=time.perf_counter()
        response=await call_next(request)
        if request.url.path.startswith(('/v1/follow','/v1/api/','/v1/admin/','/v1/circles','/v1/pins')):
            response.headers['Cache-Control']='no-store, private'
        context=getattr(request.state,'api_context',None)
        if context and not context.get('is_legacy') and request.url.path.startswith(('/v1/routes','/v1/geocode','/v1/reverse','/v1/api/')):
            await asyncio.to_thread(app.state.api_store.log_usage, context, request.url.path,
                                     request.method, response.status_code,
                                     (time.perf_counter()-started)*1000,
                                     request.client.host if request.client else None)
        return response

    identity = os.environ.get('NAVAPI_USER_AGENT', 'EzMove-API/0.1 (local development)')
    def transport(url):
        if url.startswith('https://unconfigured.invalid/'):
            raise HTTPException(503, 'Configure an upstream provider before using this endpoint')
        return request_json(url, headers={'User-Agent': identity})
    routing = router or RoutingService(os.environ.get('NAVAPI_ROUTING_URL', 'https://unconfigured.invalid'), transport)
    lookup = geocoder or Geocoder(Cache(), os.environ.get('NAVAPI_GEOCODING_URL', 'https://unconfigured.invalid'), transport)
    header = APIKeyHeader(name='X-API-Key', auto_error=False)
    requests = deque()
    lock = threading.Lock()
    slots = threading.BoundedSemaphore(4)
    geocode_slot = threading.BoundedSemaphore(1)

    def get_api_context(request: Request, value: str | None = Security(header)):
        if not value:
            raise HTTPException(401, 'Invalid API key', headers={'WWW-Authenticate': 'APIKey'})
        customer = app.state.api_store.validate_key(value)
        if customer:
            context={'customer_id':customer['customer']['id'],'customer':customer['customer'],
                     'api_key':customer['api_key'],'is_legacy':False}
            app.state.api_store.mark_used_and_check_limit(context['api_key'],context['api_key']['rate_limit_per_min'])
        elif key and hmac.compare_digest(value.encode(), key.encode()):
            context={'customer_id':None,'customer':None,'api_key':None,'is_legacy':True}
            with lock:
                now = time.monotonic()
                while requests and requests[0] <= now - 60:
                    requests.popleft()
                if len(requests) >= rate_limit:
                    raise HTTPException(429, 'Request limit reached', headers={'Retry-After': '60'})
                requests.append(now)
        else:
            raise HTTPException(401, 'Invalid API key', headers={'WWW-Authenticate': 'APIKey'})
        request.state.api_context=context
        if not slots.acquire(blocking=False):
            raise HTTPException(503, 'Service busy; retry shortly', headers={'Retry-After': '2'})
        try:
            yield context
        finally:
            slots.release()

    def require_scope(scope):
        def dependency(context=Depends(get_api_context)):
            if context['is_legacy']:
                return context
            if scope not in context['api_key']['scopes']:
                raise HTTPException(403, 'API key does not have the required scope')
            return context
        return dependency

    def require_customer(context=Depends(get_api_context)):
        if context['is_legacy']:
            raise HTTPException(403, 'A customer API key is required')
        return context

    def require_admin(value: str | None = Security(APIKeyHeader(name='X-Admin-API-Key', auto_error=False))):
        if not admin_key:
            raise HTTPException(503, 'Admin API is not configured')
        if not value or not hmac.compare_digest(value.encode(), admin_key.encode()):
            raise HTTPException(401, 'Invalid admin API key', headers={'WWW-Authenticate':'APIKey'})

    @app.exception_handler(ServiceError)
    async def service_error(_request, _error):
        return JSONResponse(status_code=502, content={'detail': 'Location provider could not complete the request. Check the location or retry later.'})

    def geocode(method, value):
        if not geocode_slot.acquire(blocking=False):
            raise HTTPException(503, 'Place lookup busy; retry shortly', headers={'Retry-After': '2'})
        try:
            return method(value)
        except ValueError:
            raise HTTPException(422, 'Invalid location query') from None
        finally:
            geocode_slot.release()

    @app.get('/health')
    def health():
        return {'status': 'ok', 'version': '0.1.0'}

    @app.post('/v1/routes', response_model=RouteResponse, dependencies=[Depends(require_scope('routes:read'))])
    def route(body: RouteRequest):
        result = routing.route(body.origin.point(), body.destination.point())
        return RouteResponse(distance_meters=result.distance, duration_seconds=result.duration,
                             geometry=Geometry(coordinates=[(p.longitude,p.latitude) for p in result.points]))

    @app.get('/v1/geocode', response_model=LookupResponse, dependencies=[Depends(require_scope('geocode:read'))])
    def search(q: str = Query(min_length=1, max_length=200)):
        if not q.strip():
            raise HTTPException(422, 'Enter a destination')
        point = geocode(lookup.search, q)
        return LookupResponse(query=q, latitude=point.latitude, longitude=point.longitude)

    @app.get('/v1/reverse', response_model=ReverseResponse, dependencies=[Depends(require_scope('geocode:read'))])
    def reverse(latitude: float = Query(ge=-90, le=90, allow_inf_nan=False),
                longitude: float = Query(ge=-180, le=180, allow_inf_nan=False)):
        point = Point(latitude,longitude)
        return ReverseResponse(latitude=latitude,longitude=longitude,name=geocode(lookup.reverse, point))

    @app.get('/v1/api/me')
    def api_me(context=Depends(require_customer)):
        customer = dict(context['customer'])
        customer['email'] = customer.pop('contact_email')
        return {'customer': customer, 'keys': app.state.api_store.get_keys_for_customer(context['customer_id'])}

    @app.post('/v1/api/keys', status_code=201)
    def create_key(context=Depends(require_customer)):
        return app.state.api_store.create_api_key(context['customer_id'])

    @app.get('/v1/api/keys')
    def list_keys(context=Depends(require_customer)):
        return {'keys': app.state.api_store.get_keys_for_customer(context['customer_id'])}

    @app.delete('/v1/api/keys/{key_id}')
    def revoke_key(key_id: str, context=Depends(require_customer)):
        return app.state.api_store.revoke_key(context['customer_id'], key_id)

    @app.get('/v1/api/usage')
    def usage(context=Depends(require_customer), start_date: str | None = None,
              end_date: str | None = None, group_by: Literal['hour','day','endpoint'] = 'day'):
        def timestamp(value, end=False):
            if value is None:
                return None
            try:
                parsed = time.strptime(value, '%Y-%m-%d')
                result = calendar.timegm(parsed)
                return result + (86400 if end else 0)
            except ValueError:
                raise HTTPException(422, 'Dates must use YYYY-MM-DD') from None
        stats=app.state.api_store.usage_stats(context['customer_id'], timestamp(start_date),
                                               timestamp(end_date, True), group_by)
        keys=app.state.api_store.get_keys_for_customer(context['customer_id'])
        stats['rate_limit_per_min']=max((item['rate_limit_per_min'] for item in keys),default=60)
        stats['daily_quota']=None
        return stats

    @app.post('/v1/admin/customers', dependencies=[Depends(require_admin)])
    def admin_create_customer(body: CustomerCreate):
        customer=app.state.api_store.create_customer(body.name, body.contact_email, body.tier)
        initial_key=app.state.api_store.create_api_key(customer['id'])
        return {'customer':customer, 'initial_key':initial_key['key']}

    @app.get('/v1/admin/customers', dependencies=[Depends(require_admin)])
    def admin_list_customers():
        return {'customers':app.state.api_store.list_customers()}

    @app.put('/v1/admin/customers/{customer_id}', dependencies=[Depends(require_admin)])
    def admin_update_customer(customer_id: str, body: CustomerUpdate):
        return {'customer':app.state.api_store.update_customer(customer_id, **body.model_dump(exclude_unset=True))}

    from .sharing import sharing_router
    app.include_router(sharing_router(lambda: app.state.sharing, identity_verifier))
    from .circles import circle_router
    app.include_router(circle_router(lambda: app.state.circle_service))
    return app


app = create_app()
