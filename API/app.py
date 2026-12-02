"""Standalone navigation HTTP API. Run from the repository root."""
import asyncio
from pathlib import Path
import hmac
import os
import threading
import time
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Security
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict, Field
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


def create_app(*, api_key=None, router=None, geocoder=None, rate_limit=60, sharing_store=None, identity_verifier=None):
    key = api_key if api_key is not None else os.environ.get('NAVAPI_KEY', '')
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
        async def cleanup():
            while True:
                await asyncio.to_thread(app.state.sharing.cleanup)
                await asyncio.sleep(10)
        task=asyncio.create_task(cleanup())
        try:
            yield
        finally:
            task.cancel()
            try: await task
            except asyncio.CancelledError: pass
            if sharing_store is None: app.state.sharing.close()

    app = FastAPI(title='EzMove Navigation API', version='0.1.0', lifespan=lifespan,
                  description='Driving routes and place lookup. Coordinates use WGS84. No live traffic estimates.')
    origins=[value.strip().rstrip('/') for value in os.environ.get('NAVAPI_CORS_ORIGINS','').split(',') if value.strip()]
    vercel_origin=os.environ.get('NAVAPI_VERCEL_URL','').strip().rstrip('/')
    if vercel_origin and vercel_origin not in origins:
        origins.append(vercel_origin)
    if origins:
        app.add_middleware(CORSMiddleware,allow_origins=origins,allow_methods=['GET','POST','PUT','DELETE'],
                           allow_headers=['Authorization','Content-Type'],allow_credentials=False)
    @app.middleware('http')
    async def private_sharing(request, call_next):
        response=await call_next(request)
        if request.url.path.startswith('/v1/follow'):
            response.headers['Cache-Control']='no-store, private'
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

    def authorized(value: str | None = Security(header)):
        if not key or not value or not hmac.compare_digest(value.encode(), key.encode()):
            raise HTTPException(401, 'Invalid API key', headers={'WWW-Authenticate': 'APIKey'})
        with lock:
            now = time.monotonic()
            while requests and requests[0] <= now - 60:
                requests.popleft()
            if len(requests) >= rate_limit:
                raise HTTPException(429, 'Request limit reached', headers={'Retry-After': '60'})
            requests.append(now)
        if not slots.acquire(blocking=False):
            raise HTTPException(503, 'Service busy; retry shortly', headers={'Retry-After': '2'})
        try:
            yield
        finally:
            slots.release()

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

    @app.post('/v1/routes', response_model=RouteResponse, dependencies=[Depends(authorized)])
    def route(body: RouteRequest):
        result = routing.route(body.origin.point(), body.destination.point())
        return RouteResponse(distance_meters=result.distance, duration_seconds=result.duration,
                             geometry=Geometry(coordinates=[(p.longitude,p.latitude) for p in result.points]))

    @app.get('/v1/geocode', response_model=LookupResponse, dependencies=[Depends(authorized)])
    def search(q: str = Query(min_length=1, max_length=200)):
        if not q.strip():
            raise HTTPException(422, 'Enter a destination')
        point = geocode(lookup.search, q)
        return LookupResponse(query=q, latitude=point.latitude, longitude=point.longitude)

    @app.get('/v1/reverse', response_model=ReverseResponse, dependencies=[Depends(authorized)])
    def reverse(latitude: float = Query(ge=-90, le=90, allow_inf_nan=False),
                longitude: float = Query(ge=-180, le=180, allow_inf_nan=False)):
        point = Point(latitude,longitude)
        return ReverseResponse(latitude=latitude,longitude=longitude,name=geocode(lookup.reverse, point))

    from .sharing import sharing_router
    app.include_router(sharing_router(lambda: app.state.sharing, identity_verifier))
    return app


app = create_app()
