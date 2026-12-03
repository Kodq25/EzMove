"""MapViewModel port. Public methods and dispatched completions use the UI thread."""
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor

from .geometry import distance, match_route
from .models import Point, Route

LOG = logging.getLogger(__name__)


class MapViewModel:
    def __init__(self, store, router, geocoder, dispatch, changed=lambda: None, clock=time.monotonic):
        self.store, self.router, self.geocoder = store, router, geocoder
        self.dispatch, self.changed, self.clock = dispatch, changed, clock
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="navigation")
        self.location = self.route = self.destination = None
        self.route_points = ()
        self.session_id = None
        self.remaining = self.eta = 0.0
        self.segment = 0
        self.error = ""
        self.loading = self.closed = False
        self.generation = 0
        self.last_request = self.last_fix_write = -float("inf")
        self.last_reroute = None
        self.future = None
        self.dynamic = False
        self.dynamic_target = None
        self.last_end_status = None
        self.preview = False
        self.preview_query = None
        self.last_off_route = False
        self._restore()

    def _restore(self):
        identifier = self.store.device.get("activeSessionId")
        session = self.store.document("navigationSessions/" + identifier) if identifier else None
        if session and session.get("status") == "active":
            record = self.store.document("routes/" + session["routeId"])
            if record:
                points = tuple(Point(lat, lon) for lon, lat in json.loads(record["polyline"])["coordinates"])
                self.route = Route(points, record["distanceMeters"], record["durationSeconds"])
                dest = record["destination"]
                self.destination = Point(dest["latitude"], dest["longitude"])
                self.session_id, self.route_points = identifier, points
                self.remaining, self.eta = self.route.distance, self.route.duration

    def request_destination(self, query, preview=False):
        if self.closed:
            return
        if self.location is None:
            self.error = "Waiting for GPS. Enable location or enter a preview origin."
            self.changed()
            return
        if not query.strip():
            self.error = "Enter a destination"
            self.changed()
            return
        self._request(self.location.point, query=query.strip(), preview=preview)

    def request_route(self, origin, destination):
        self._request(origin, destination=destination)

    def request_route_via(self, origin, waypoint, destination):
        self._request(origin, destination=destination, waypoint=waypoint)

    def _request(self, origin, destination=None, query=None, reroute=False, preview=False, waypoint=None):
        if self.closed:
            return
        self.generation += 1
        generation = self.generation
        if self.future:
            self.future.cancel()
        self.loading, self.error = True, ""
        self.last_request = self.clock()

        def work():
            target = destination if destination is not None else self.geocoder.search(query)
            if waypoint is None:
                route = self.router.route(origin, target)
            else:
                first = self.router.route(origin, waypoint)
                second = self.router.route(waypoint, target)
                route = Route(first.points + second.points[1:], first.distance + second.distance,
                              first.duration + second.duration)
            return target, route

        future = self.executor.submit(work)
        self.future = future

        def done(result):
            if not result.cancelled():
                self.dispatch(lambda: self._complete(generation, origin, query, reroute, result, preview, waypoint))

        future.add_done_callback(done)
        self.changed()

    def _complete(self, generation, origin, query, reroute, future, preview=False, waypoint=None):
        if self.closed or generation != self.generation:
            return
        try:
            destination, route = future.result()
            if preview and self.session_id:
                raise ValueError("End current navigation before previewing another route")
            session_id = None if preview or self.dynamic else self.store.save_route(origin, destination, route, self.session_id, reroute)
            self.preview, self.preview_query = preview, query
            self.route, self.destination, self.session_id = route, destination, session_id
            self.route_points, self.segment = route.points, 0
            self.remaining, self.eta = route.distance, route.duration
            self.last_reroute = origin
            if query:
                self.store.record_query(query)
            if self.location:
                self._progress(self.location)
        except Exception as error:
            LOG.exception("Route request failed")
            self.error = str(error) or "Unable to load route"
        finally:
            self.loading = False
            self.changed()

    def start_navigation(self):
        if not self.preview or not self.route or not self.location:
            return
        self.session_id = self.store.save_route(self.location.point, self.destination, self.route)
        self.preview = False
        self.changed()

    def _progress(self, fix):
        offset, segment, snapped, length = match_route(fix.point, self.route.points, self.segment)
        off_route = offset > max(50.0, fix.accuracy)
        if not off_route and fix.accuracy <= 50:
            total = sum(distance(a, b) for a, b in zip(self.route.points, self.route.points[1:]))
            remaining = self.route.distance * length / total if total else 0
            if remaining <= self.remaining:
                self.segment = segment
                self.route_points = (snapped,) + self.route.points[segment + 1:]
                self.remaining = remaining
            self.eta = self.route.duration * self.remaining / self.route.distance if self.route.distance else 0
        return off_route

    def update_location(self, fix):
        if self.closed:
            return
        self.location = fix
        if self.route and (self.session_id or self.dynamic):
            off_route = self._progress(fix)
            self.last_off_route = off_route
            stamp = self.clock()
            try:
                if not self.dynamic and stamp - self.last_fix_write >= 5:
                    self.store.record_fix(self.session_id, fix, self.remaining, self.eta, off_route)
                    self.last_fix_write = stamp
                if (not self.dynamic and not self.loading and not off_route and fix.accuracy <= 30 and self.remaining <= 30
                        and distance(fix.point, self.route.points[-1]) <= 30):
                    self.end_navigation("completed")
                    return
                if (off_route and self.store.get("auto_reroute", True) and not self.loading
                        and fix.accuracy <= 50 and stamp - self.last_request >= 20
                        and (self.last_reroute is None or distance(self.last_reroute, fix.point) >= 40)):
                    self._request(fix.point, destination=self.dynamic_target if self.dynamic and self.dynamic_target else self.destination, reroute=True)
            except Exception as error:
                LOG.exception("Unable to persist navigation progress")
                self.error = str(error)
        self.changed()

    def end_navigation(self, status="cancelled"):
        # Commit first: a failed write must not silently lose the active session.
        if self.session_id:
            self.store.end_session(self.session_id, status)
        self.last_end_status = status
        self.generation += 1
        if self.future:
            self.future.cancel()
        self.preview = False
        self.session_id = self.route = self.destination = None
        self.route_points = ()
        self.remaining = self.eta = 0
        self.loading = False
        self.changed()

    def close(self):
        self.closed = True
        self.generation += 1
        self.executor.shutdown(wait=False, cancel_futures=True)
