import json
import os
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from .models import Point, Route, parse_coordinates


class ServiceError(RuntimeError):
    pass


def secure_url(url):
    if urlparse(url).scheme != "https" or not urlparse(url).netloc:
        raise ValueError("Service URLs must use HTTPS")
    return url.rstrip("/")


def request_json(url, payload=None, headers=None, method=None, form=False):
    data = None
    request_headers = {"User-Agent": "NavApp-Python/1.0 (Android navigation)",
                       "Accept": "application/json"}
    if payload is not None:
        data = (urlencode(payload) if form else json.dumps(payload, allow_nan=False)).encode()
        request_headers["Content-Type"] = ("application/x-www-form-urlencoded" if form
                                           else "application/json")
    request_headers.update(headers or {})
    try:
        with urlopen(Request(url, data=data, headers=request_headers, method=method), timeout=15) as response:
            raw = response.read(8 * 1024 * 1024 + 1)
            if len(raw) > 8 * 1024 * 1024:
                raise ServiceError("Service response is too large")
            return json.loads(raw)
    except HTTPError as error:
        raise ServiceError(f"Service returned HTTP {error.code}") from error
    except (URLError, TimeoutError, OSError, ValueError) as error:
        raise ServiceError("Network unavailable or invalid service response") from error


class RoutingService:
    def __init__(self, base_url="https://router.project-osrm.org", transport=request_json):
        self.base_url = secure_url(base_url)
        self.transport = transport

    def route(self, origin, destination):
        coords = f"{origin.longitude:.7f},{origin.latitude:.7f};{destination.longitude:.7f},{destination.latitude:.7f}"
        data = self.transport(f"{self.base_url}/route/v1/driving/{coords}"
                              "?overview=full&geometries=geojson&alternatives=true")
        if not isinstance(data, dict) or data.get("code") != "Ok" or not data.get("routes"):
            raise ServiceError("No drivable route was found")
        routes = []
        for item in data["routes"]:
            try:
                if item["geometry"]["type"] != "LineString":
                    continue
                points = tuple(Point(float(c[1]), float(c[0])) for c in item["geometry"]["coordinates"])
                routes.append(Route(points, float(item["distance"]), float(item["duration"])))
            except (KeyError, TypeError, IndexError, ValueError):
                continue
        if not routes:
            raise ServiceError("Routing service returned invalid geometry")
        return min(routes, key=lambda route: route.distance)


class Geocoder:
    def __init__(self, store, base_url="https://nominatim.openstreetmap.org", transport=request_json):
        self.store, self.transport = store, transport
        self.base_url = secure_url(base_url)
        self.lock = threading.Lock()
        self.last_request = -float("inf")

    def search(self, query):
        query = query.strip()
        if not query:
            raise ValueError("Enter a destination")
        direct = parse_coordinates(query)
        if direct:
            return direct
        key = self.base_url + "|" + query.casefold()
        with self.lock:
            cached = self.store.get("geocode:" + key)
            if cached:
                return Point(*cached)
            if 'ANDROID_ARGUMENT' in os.environ:
                try:
                    from .android_geocoder import search
                    point = search(query)
                except Exception:
                    point = None
                if point is not None:
                    self.store.set("geocode:" + key, [point.latitude, point.longitude])
                    return point
            time.sleep(max(0, 1.1 - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            data = self.transport(self.base_url + "/search?" + urlencode(
                {"q": query, "format": "jsonv2", "limit": 1}))
            if not data:
                raise ServiceError("Destination not found. Add the town/city or use a saved location.")
            try:
                point = Point(float(data[0]["lat"]), float(data[0]["lon"]))
            except (KeyError, IndexError, TypeError, ValueError) as error:
                raise ServiceError("Geocoder returned invalid coordinates") from error
            self.store.set("geocode:" + key, [point.latitude, point.longitude])
            return point

    @staticmethod
    def short_address(data):
        """Keep a landmark/street and locality, omitting administrative areas."""
        if not isinstance(data, dict):
            return None
        address = data.get('address') or {}
        parts = []
        def add(value):
            if isinstance(value, str) and value.strip() and value.strip().casefold() not in [p.casefold() for p in parts]:
                parts.append(value.strip())
        add(data.get('name'))
        street = address.get('road') or address.get('pedestrian') or address.get('footway')
        if street:
            add(' '.join(str(v) for v in (address.get('house_number'), street) if v))
        add(address.get('suburb') or address.get('neighbourhood') or address.get('quarter'))
        add(address.get('city') or address.get('town') or address.get('village') or address.get('hamlet'))
        return ', '.join(parts) or None

    def reverse(self, point):
        """Resolve a user-requested position; share search throttling and cache."""
        key = f"reverse-short-v1:{self.base_url}|{point.latitude:.5f},{point.longitude:.5f}"
        with self.lock:
            cached = self.store.get(key)
            if isinstance(cached, str) and cached:
                return cached
            if 'ANDROID_ARGUMENT' in os.environ:
                try:
                    from .android_geocoder import reverse
                    name = reverse(point)
                except Exception:
                    name = None
                if name:
                    self.store.set(key, name)
                    return name
            time.sleep(max(0, 1.1 - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            data = self.transport(self.base_url + '/reverse?' + urlencode({
                'lat': point.latitude, 'lon': point.longitude,
                'format': 'jsonv2', 'zoom': 18, 'addressdetails': 1}))
            name = self.short_address(data)
            if not isinstance(name, str) or not name.strip():
                raise ServiceError('No address name available for this location')
            name = name.strip()
            self.store.set(key, name)
            return name
