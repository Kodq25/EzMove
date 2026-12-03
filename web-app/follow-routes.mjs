// Pure validation for host route snapshots and viewer route responses.
export function validJourney(value) {
  const point = p => Array.isArray(p) && p.length === 2 && Number.isFinite(p[0]) && Math.abs(p[0]) <= 90 && Number.isFinite(p[1]) && Math.abs(p[1]) <= 180;
  return !!value && typeof value.revision === 'string' && /^[a-f0-9]{64}$/.test(value.revision) &&
    Array.isArray(value.points) && value.points.length >= 2 && value.points.length <= 12000 && value.points.every(point) &&
    !!value.destination && point([value.destination.latitude,value.destination.longitude]) &&
    Number.isFinite(value.distance) && value.distance >= 0 && Number.isFinite(value.duration) && value.duration >= 0;
}
export function validRoute(route) {
  return !!route && Number.isFinite(route.distance) && route.distance >= 0 && Number.isFinite(route.duration) && route.duration >= 0 &&
    route.geometry?.type === 'LineString' && Array.isArray(route.geometry.coordinates) && route.geometry.coordinates.length >= 2 &&
    route.geometry.coordinates.every(p => Array.isArray(p) && p.length >= 2 && Number.isFinite(p[0]) && Math.abs(p[0]) <= 180 && Number.isFinite(p[1]) && Math.abs(p[1]) <= 90);
}
