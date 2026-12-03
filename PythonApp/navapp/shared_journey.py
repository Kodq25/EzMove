"""Validated, bounded snapshots of the host's actual planned route."""
import hashlib
import json
from .models import Point, Route

MAX_POINTS = 12000

def snapshot(route, destination):
    if not 2 <= len(route.points) <= MAX_POINTS:
        raise ValueError('This route is too large to share; choose a shorter route.')
    value = {'points': [[p.latitude, p.longitude] for p in route.points],
             'destination': {'latitude': destination.latitude, 'longitude': destination.longitude},
             'distance': route.distance, 'duration': route.duration}
    value['revision'] = hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return value

def parse(value):
    if not isinstance(value, dict):
        raise ValueError('Shared route is unavailable')
    points = value.get('points')
    if not isinstance(points, list) or not 2 <= len(points) <= MAX_POINTS:
        raise ValueError('Invalid shared route geometry')
    if any(not isinstance(p, list) or len(p) != 2 for p in points):
        raise ValueError('Invalid shared route coordinates')
    destination = Point(**value['destination'])
    route = Route(tuple(Point(*p) for p in points), value['distance'], value['duration'])
    return destination, route
