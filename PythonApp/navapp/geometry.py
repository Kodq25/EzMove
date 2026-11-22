"""Spherical distance and local segment projection (not nearest-vertex matching)."""
from math import asin, cos, hypot, radians, sin, sqrt
from .models import Point

EARTH = 6371008.8


def distance(a: Point, b: Point) -> float:
    lat1, lat2 = radians(a.latitude), radians(b.latitude)
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin(
        radians(b.longitude - a.longitude) / 2) ** 2
    return 2 * EARTH * asin(min(1.0, sqrt(h)))


def longitude_delta(a, b):
    return (b - a + 180) % 360 - 180


def project(p: Point, a: Point, b: Point):
    scale = max(1e-9, cos(radians(p.latitude)))
    ax = radians(longitude_delta(p.longitude, a.longitude)) * EARTH * scale
    ay = radians(a.latitude - p.latitude) * EARTH
    bx = ax + radians(longitude_delta(a.longitude, b.longitude)) * EARTH * scale
    by = radians(b.latitude - p.latitude) * EARTH
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    t = max(0.0, min(1.0, -(ax * dx + ay * dy) / denom)) if denom else 0.0
    snapped = Point(a.latitude + t * (b.latitude - a.latitude),
                    (a.longitude + t * longitude_delta(a.longitude, b.longitude) + 180) % 360 - 180)
    return hypot(ax + t * dx, ay + t * dy), t, snapped


def match_route(point, points, start_segment=0):
    """Return cross-track distance, segment, projected point and remaining length.

    Search from previous progress, so GPS jitter cannot resurrect completed legs.
    At intersections ties favor the earliest remaining segment.
    """
    best = None
    for i in range(start_segment, len(points) - 1):
        offset, fraction, snapped = project(point, points[i], points[i + 1])
        if best is None or offset < best[0] - 0.01:
            best = (offset, i, fraction, snapped)
    if best is None:
        raise ValueError("No remaining route segment")
    offset, i, fraction, snapped = best
    remaining = (1 - fraction) * distance(points[i], points[i + 1])
    remaining += sum(distance(a, b) for a, b in zip(points[i + 1:], points[i + 2:]))
    return offset, i, snapped, remaining
