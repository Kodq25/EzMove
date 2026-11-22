"""Heading calculations, independent of Android and Kivy."""
from math import atan2, cos, degrees, isfinite, radians, sin, sqrt


def smooth_heading(previous, heading, weight=0.2):
    if not isfinite(heading):
        raise ValueError("Heading must be finite")
    if previous is None:
        return heading % 360
    return (previous + ((heading - previous + 180) % 360 - 180) * weight) % 360


def bearing(a, b):
    lat1, lat2 = radians(a.latitude), radians(b.latitude)
    delta = radians(b.longitude - a.longitude)
    return degrees(atan2(sin(delta) * cos(lat2),
                         cos(lat1) * sin(lat2) - sin(lat1) * cos(lat2) * cos(delta))) % 360


def vector_heading(values, rotation=0):
    x, y, z = values[:3]
    w = values[3] if len(values) >= 4 else sqrt(max(0, 1 - x*x - y*y - z*z))
    return (degrees(atan2(2 * (x*y - z*w), 1 - 2 * (x*x + z*z))) + rotation * 90) % 360


def magnetic_heading(gravity, magnetic, rotation=0):
    ax, ay, az = gravity
    ex, ey, ez = magnetic
    hx, hy, hz = ey*az-ez*ay, ez*ax-ex*az, ex*ay-ey*ax
    hnorm, anorm = sqrt(hx*hx+hy*hy+hz*hz), sqrt(ax*ax+ay*ay+az*az)
    if hnorm < 0.1 or anorm < 0.1:
        return None
    hx, hy, hz = hx/hnorm, hy/hnorm, hz/hnorm
    ax, ay, az = ax/anorm, ay/anorm, az/anorm
    my = az*hx - ax*hz
    return (degrees(atan2(hy, my)) + rotation * 90) % 360
