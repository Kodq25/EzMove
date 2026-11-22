from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Point:
    latitude: float
    longitude: float

    def __post_init__(self):
        if not (isfinite(self.latitude) and -90 <= self.latitude <= 90
                and isfinite(self.longitude) and -180 <= self.longitude <= 180):
            raise ValueError("Coordinates must be finite and within latitude/longitude bounds")


@dataclass(frozen=True)
class Fix:
    point: Point
    accuracy: float = 0.0
    bearing: float | None = None
    speed: float | None = None

    def __post_init__(self):
        if not isfinite(self.accuracy) or self.accuracy < 0:
            raise ValueError("Invalid GPS accuracy")
        if self.speed is not None and (not isfinite(self.speed) or self.speed < 0):
            raise ValueError("Invalid GPS speed")
        if self.bearing is not None and (not isfinite(self.bearing) or not 0 <= self.bearing < 360):
            raise ValueError("Invalid GPS bearing")


@dataclass(frozen=True)
class Route:
    points: tuple[Point, ...]
    distance: float
    duration: float

    def __post_init__(self):
        if len(self.points) < 2:
            raise ValueError("Route must contain at least two points")
        if not all(isfinite(v) and v >= 0 for v in (self.distance, self.duration)):
            raise ValueError("Invalid route distance or duration")


def parse_coordinates(text: str) -> Point | None:
    parts = text.replace(",", " ").split()
    if len(parts) != 2:
        return None
    try:
        lat, lon = map(float, parts)
    except ValueError:
        return None
    return Point(lat, lon)
