import json
import queue
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from navapp.cloud import FirebaseSync, encode, decode
from navapp.geometry import distance, match_route, project
from navapp.models import Point, Fix, Route, parse_coordinates
from navapp.services import RoutingService, Geocoder, ServiceError
from navapp.storage import Store
from navapp.viewmodel import MapViewModel


ORIGIN = Point(0, 0)
DEST = Point(0, 0.02)
ROUTE = Route((ORIGIN, DEST), 2224, 180)


class StorageCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "test.db"
        self.store = Store(self.path)

    def tearDown(self):
        self.store.close()
        self.directory.cleanup()

    def test_identity_survives_reopening(self):
        device = self.store.device
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(device, self.store.device)

    def test_route_session_device_are_atomic(self):
        original_put = self.store._put

        def fail_session(path, body, **kwargs):
            if path.startswith("navigationSessions/"):
                raise OSError("disk full")
            original_put(path, body, **kwargs)

        with patch.object(self.store, "_put", side_effect=fail_session):
            with self.assertRaises(OSError):
                self.store.save_route(ORIGIN, DEST, ROUTE)
        self.assertIsNone(self.store.device["activeSessionId"])
        self.assertFalse(any(p.startswith("routes/") for p, _, _ in self.store.pending()))

    def test_reroute_updates_session_and_geometry(self):
        sid = self.store.save_route(ORIGIN, DEST, ROUTE)
        route_id = self.store.document("navigationSessions/" + sid)["routeId"]
        same_sid = self.store.save_route(Point(0.001, 0), DEST, ROUTE, sid, True)
        session = self.store.document("navigationSessions/" + sid)
        self.assertEqual(sid, same_sid)
        self.assertEqual(1, session["recalcCount"])
        self.assertNotEqual(route_id, session["routeId"])
        self.store.end_session(sid)
        self.assertIsNone(self.store.device["activeSessionId"])

    def test_history_deduplicates_limits_and_deletes(self):
        for i in range(25):
            self.store.record_query(f"Place {i}")
        self.store.record_query(" PLACE 24 ")
        self.assertEqual(20, len(self.store.history()))
        self.assertEqual("PLACE 24", self.store.history()[0])
        self.store.delete_history("place 24")
        self.assertEqual(19, len(self.store.history()))
        self.store.delete_history()
        self.assertEqual([], self.store.history())

    def test_ack_does_not_lose_changes_during_upload(self):
        sid = self.store.save_route(ORIGIN, DEST, ROUTE)
        pending = self.store.pending()
        self.store.end_session(sid)
        self.store.acknowledge([(path, version) for path, _, version in pending])
        self.assertIn("navigationSessions/" + sid, [p for p, _, _ in self.store.pending()])

    def test_geocoder_cache_and_url_encoding(self):
        transport = Mock(return_value=[{"lat": "5.0", "lon": "-1.0"}])
        coder = Geocoder(self.store, transport=transport)
        self.assertEqual(Point(5, -1), coder.search("A & B"))
        coder.search("a & b")
        self.assertEqual(1, transport.call_count)
        self.assertIn("q=A+%26+B", transport.call_args.args[0])

    def test_failed_cloud_commit_stays_pending(self):
        sync = FirebaseSync(self.store, "key", "project", Mock(side_effect=ServiceError("offline")))
        sync.token, sync.expires, sync.uid = "token", float("inf"), "uid"
        pending = self.store.pending()
        with self.assertRaises(ServiceError):
            sync.sync()
        self.assertEqual(pending, self.store.pending())

    def test_refresh_failure_never_creates_new_identity(self):
        self.store.set("firebase_auth:project", {"refresh_token": "refresh", "uid": "uid"})
        transport = Mock(side_effect=ServiceError("offline"))
        sync = FirebaseSync(self.store, "key", "project", transport)
        with self.assertRaises(ServiceError):
            sync.authenticate()
        self.assertEqual(1, transport.call_count)
        self.assertIn("securetoken", transport.call_args.args[0])
        self.assertEqual("uid", self.store.get("firebase_auth:project")["uid"])

    def test_cloud_commit_then_paginated_places(self):
        transport = Mock(side_effect=[{}, {"nextPageToken": "next", "documents": []}, {
            "documents": [{"name": "projects/p/databases/(default)/documents/places/market", "fields": {
                "name": encode("Market"), "latitude": encode(4.9), "longitude": encode(-1.75)}}]}])
        sync = FirebaseSync(self.store, "key", "project", transport)
        sync.token, sync.expires, sync.uid = "token", float("inf"), "uid"
        sync.sync()
        self.assertEqual([], self.store.pending())
        self.assertEqual("Market", self.store.places()[0]["name"])
        self.assertIn("pageToken=next", transport.call_args.args[0])


class GeometryCase(unittest.TestCase):
    def test_sparse_route_midpoint_is_on_road(self):
        offset, segment, snapped, remaining = match_route(Point(0, 0.01), ROUTE.points)
        self.assertAlmostEqual(0, offset, places=6)
        self.assertAlmostEqual(1112, remaining, delta=2)

    def test_segment_projection_clamps_endpoints(self):
        offset, fraction, point = project(Point(0, -0.01), ORIGIN, DEST)
        self.assertEqual(0, fraction)
        self.assertEqual(ORIGIN, point)
        self.assertGreater(offset, 1000)

    def test_dateline_distance_and_projection(self):
        a, b = Point(0, 179.99), Point(0, -179.99)
        self.assertLess(distance(a, b), 2300)
        self.assertLess(project(Point(0, 180), a, b)[0], 1)

    def test_duplicate_vertices(self):
        self.assertEqual(0, project(ORIGIN, ORIGIN, ORIGIN)[0])

    def test_reject_nonfinite_and_out_of_bounds(self):
        for text in ("nan, 0", "91, 0", "0, inf", "0, 181"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_coordinates(text)
        self.assertIsNone(parse_coordinates("Market Circle"))


class RoutingCase(unittest.TestCase):
    def test_shortest_valid_route_and_coordinate_order(self):
        def route(length):
            return {"distance": length, "duration": 10, "geometry": {
                "type": "LineString", "coordinates": [[-1, 5], [-2, 6]]}}
        transport = Mock(return_value={"code": "Ok", "routes": [route(30), route(20), route(float("nan"))]})
        result = RoutingService(transport=transport).route(Point(5, -1), Point(6, -2))
        self.assertEqual(20, result.distance)
        self.assertEqual(Point(5, -1), result.points[0])
        self.assertIn("-1.0000000,5.0000000;-2.0000000,6.0000000", transport.call_args.args[0])

    def test_no_route_is_an_explicit_error(self):
        router = RoutingService(transport=lambda url: {"code": "NoRoute", "routes": []})
        with self.assertRaises(ServiceError):
            router.route(ORIGIN, DEST)

    def test_firestore_types(self):
        value = {"ts": "2026-11-05T00:00:00Z", "geo": {"latitude": 5.0, "longitude": -1.0},
                 "count": 2, "active": True, "items": [None, "x"]}
        encoded = encode(value)
        self.assertIn("timestampValue", encoded["mapValue"]["fields"]["ts"])
        self.assertIn("geoPointValue", encoded["mapValue"]["fields"]["geo"])
        self.assertEqual(value, decode(encoded))


class ViewModelCase(unittest.TestCase):
    def setUp(self):
        StorageCase.setUp(self)
        self.callbacks = queue.Queue()
        self.router = Mock()
        self.router.route.return_value = ROUTE
        self.time = 100.0
        self.vm = MapViewModel(self.store, self.router, Mock(), self.callbacks.put, clock=lambda: self.time)

    def tearDown(self):
        self.vm.close()
        self.vm.executor.shutdown(wait=True)
        StorageCase.tearDown(self)

    def complete(self):
        self.callbacks.get(timeout=3)()

    def start_route(self):
        self.vm.request_route(ORIGIN, DEST)
        self.complete()

    def test_newest_destination_wins_out_of_order_responses(self):
        release, started = threading.Event(), threading.Event()
        other = Point(0.02, 0)

        def fetch(origin, destination):
            if destination == DEST:
                started.set()
                release.wait(3)
                return ROUTE
            return Route((ORIGIN, other), 2224, 180)

        self.router.route.side_effect = fetch
        self.vm.request_route(ORIGIN, DEST)
        self.assertTrue(started.wait(2))
        self.vm.request_route(ORIGIN, other)
        self.complete()
        release.set()
        self.complete()
        self.assertEqual(other, self.vm.destination)
        self.assertEqual(other, self.vm.route.points[-1])

    def test_failure_preserves_current_route_and_reports_error(self):
        self.start_route()
        self.router.route.side_effect = ServiceError("offline")
        self.vm.request_route(ORIGIN, Point(1, 1))
        with self.assertLogs("navapp.viewmodel", level="ERROR"):
            self.complete()
        self.assertEqual(ROUTE, self.vm.route)
        self.assertEqual(DEST, self.vm.destination)
        self.assertEqual("offline", self.vm.error)
        self.assertFalse(self.vm.loading)

    def test_no_reroute_for_normal_progress_or_bad_accuracy(self):
        self.start_route()
        self.time += 30
        self.vm.update_location(Fix(Point(0, 0.01), 5))
        self.assertEqual(1, self.router.route.call_count)
        self.assertAlmostEqual(1112, self.vm.remaining, delta=3)
        self.vm.update_location(Fix(Point(0.002, 0.01), 200))
        self.assertEqual(1, self.router.route.call_count)

    def test_off_route_reroute_persists_and_is_throttled(self):
        self.start_route()
        self.time += 30
        self.vm.update_location(Fix(Point(0.001, 0.01), 5))
        self.complete()
        session = self.store.document("navigationSessions/" + self.vm.session_id)
        self.assertEqual(1, session["recalcCount"])
        self.vm.update_location(Fix(Point(0.002, 0.01), 5))
        self.assertEqual(2, self.router.route.call_count)

    def test_stopped_navigation_cannot_be_revived_by_late_result(self):
        self.vm.request_route(ORIGIN, DEST)
        self.vm.end_navigation()
        self.complete()
        self.assertIsNone(self.vm.route)
        self.assertIsNone(self.store.device["activeSessionId"])

    def test_session_save_failure_does_not_activate_route(self):
        with patch.object(self.store, "save_route", side_effect=OSError("disk full")):
            with self.assertLogs("navapp.viewmodel", level="ERROR"):
                self.start_route()
        self.assertIsNone(self.vm.session_id)
        self.assertIsNone(self.vm.route)
        self.assertIn("disk full", self.vm.error)

    def test_session_end_failure_preserves_state(self):
        self.start_route()
        sid = self.vm.session_id
        with patch.object(self.store, "end_session", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.vm.end_navigation()
        self.assertEqual(sid, self.vm.session_id)

    def test_restore_and_arrival(self):
        self.start_route()
        self.vm.close()
        self.vm.executor.shutdown(wait=True)
        self.vm = MapViewModel(self.store, self.router, Mock(), self.callbacks.put)
        sid = self.vm.session_id
        self.assertEqual(ROUTE, self.vm.route)
        self.vm.update_location(Fix(DEST, 5))
        self.assertIsNone(self.vm.route)
        self.assertEqual("completed", self.store.document("navigationSessions/" + sid)["status"])

    def test_jitter_does_not_resurrect_completed_line(self):
        self.start_route()
        self.vm.update_location(Fix(Point(0, 0.01), 5))
        points = self.vm.route_points
        remaining = self.vm.remaining
        self.vm.update_location(Fix(Point(0, 0.0099), 5))
        self.assertEqual(points, self.vm.route_points)
        self.assertEqual(remaining, self.vm.remaining)

    def test_bad_accuracy_does_not_advance_route(self):
        self.start_route()
        self.vm.update_location(Fix(Point(0, 0.019), 200))
        self.assertEqual(ROUTE.points, self.vm.route_points)
        self.assertEqual(ROUTE.distance, self.vm.remaining)


if __name__ == "__main__":
    unittest.main()
