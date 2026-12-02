"""SQLite transactions keep device, route and session changes consistent offline."""
import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from uuid import uuid4


def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class Store:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS documents (
                path TEXT PRIMARY KEY, body TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
                synced INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS history (key TEXT PRIMARY KEY, query TEXT NOT NULL, ts TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS circle_outbox (
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, circle_id TEXT NOT NULL,
                body TEXT NOT NULL, dedupe_key TEXT UNIQUE, created_at REAL NOT NULL,
                expires_at REAL, attempts INTEGER NOT NULL DEFAULT 0);
        """)
        if not self.get("device_id"):
            identifier = uuid4().hex
            with self.lock, self.db:
                self._set("device_id", identifier)
                self._put("devices/" + identifier, {
                    "id": identifier, "anonId": "anon_" + uuid4().hex,
                    "platform": "android", "appVersion": "1.0", "createdAt": now(),
                    "lastSeenAt": now(), "activeSessionId": None})

    def _set(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)",
                        (key, json.dumps(value, allow_nan=False)))

    def set(self, key, value):
        with self.lock, self.db:
            self._set(key, value)

    def get(self, key, default=None):
        with self.lock:
            row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def _put(self, path, body, synced=0):
        self.db.execute("""INSERT INTO documents(path, body, synced) VALUES (?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET body=excluded.body,
            version=documents.version+1, synced=excluded.synced""",
            (path, json.dumps(body, allow_nan=False), synced))

    def document(self, path):
        with self.lock:
            row = self.db.execute("SELECT body FROM documents WHERE path=?", (path,)).fetchone()
            return json.loads(row[0]) if row else None

    @property
    def device(self):
        return self.document("devices/" + self.get("device_id"))

    def save_route(self, origin, destination, route, session_id=None, reroute=False):
        with self.lock, self.db:
            device = self.device
            route_id = uuid4().hex
            stamp = now()
            session = self.document("navigationSessions/" + session_id) if session_id else None
            if not session or session.get("status") != "active":
                session_id = uuid4().hex
                session = {"id": session_id, "deviceId": device["id"], "anonId": device["anonId"],
                           "startedAt": stamp, "recalcCount": 0}
            points = route.points
            self._put("routes/" + route_id, {
                "id": route_id, "anonId": device["anonId"],
                "origin": {"latitude": origin.latitude, "longitude": origin.longitude, "label": "Origin"},
                "destination": {"latitude": destination.latitude, "longitude": destination.longitude, "label": "Destination"},
                "distanceMeters": route.distance, "durationSeconds": route.duration,
                "polyline": json.dumps({"type": "LineString", "coordinates": [[p.longitude, p.latitude] for p in points]}),
                "overviewBounds": {"swLat": min(p.latitude for p in points), "neLat": max(p.latitude for p in points),
                                   "swLng": min(p.longitude for p in points), "neLng": max(p.longitude for p in points)},
                "legs": [], "maneuvers": [], "waypoints": [], "createdAt": stamp,
                "expiresAt": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat().replace("+00:00", "Z")})
            session.update(routeId=route_id, status="active", endedAt=None, lastProgressAt=stamp,
                           remainingMeters=route.distance, etaSeconds=route.duration,
                           currentLegIndex=0, currentStepIndex=0, offRoute=False,
                           recalcCount=session["recalcCount"] + int(reroute))
            self._put("navigationSessions/" + session_id, session)
            device.update(activeSessionId=session_id, lastSeenAt=stamp)
            self._put("devices/" + device["id"], device)
            return session_id

    def record_fix(self, session_id, fix, remaining, eta, off_route):
        with self.lock, self.db:
            session = self.document("navigationSessions/" + session_id)
            if not session or session["status"] != "active":
                return
            stamp, identifier = now(), uuid4().hex
            self._put(f"navigationSessions/{session_id}/locationUpdates/{identifier}", {
                "id": identifier, "ts": stamp,
                "geo": {"latitude": fix.point.latitude, "longitude": fix.point.longitude},
                "speedMps": fix.speed, "bearing": fix.bearing, "accuracyM": fix.accuracy})
            session.update(lastLocationAt=stamp, lastProgressAt=stamp, remainingMeters=remaining,
                           etaSeconds=eta, offRoute=off_route)
            self._put("navigationSessions/" + session_id, session)

    def end_session(self, session_id, status="inactive"):
        if status not in ("inactive", "completed", "cancelled"):
            raise ValueError("Invalid session status")
        with self.lock, self.db:
            session = self.document("navigationSessions/" + session_id)
            if session:
                session.update(status=status, endedAt=now(), lastProgressAt=now())
                self._put("navigationSessions/" + session_id, session)
            device = self.device
            if device["activeSessionId"] == session_id:
                device.update(activeSessionId=None, lastSeenAt=now())
                self._put("devices/" + device["id"], device)

    def record_query(self, query):
        query = query.strip()
        if not query:
            return
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO history VALUES (?, ?, ?)", (query.casefold(), query, now()))
            self.db.execute("DELETE FROM history WHERE key NOT IN (SELECT key FROM history ORDER BY ts DESC LIMIT 20)")

    def history(self):
        with self.lock:
            return [row[0] for row in self.db.execute("SELECT query FROM history ORDER BY ts DESC")]

    def delete_history(self, query=None):
        with self.lock, self.db:
            if query is None:
                self.db.execute("DELETE FROM history")
            else:
                self.db.execute("DELETE FROM history WHERE key=?", (query.strip().casefold(),))

    def save_place(self, name, point):
        if not name.strip():
            raise ValueError("Enter a place name")
        identifier, stamp = uuid4().hex, now()
        with self.lock, self.db:
            self._put("places/" + identifier, {
                "id": identifier, "name": name.strip(), "latitude": point.latitude,
                "longitude": point.longitude, "type": "Saved", "notes": "",
                "createdAt": stamp, "updatedAt": stamp})

    def places(self):
        with self.lock:
            return [json.loads(r[0]) for r in self.db.execute("SELECT body FROM documents WHERE path LIKE 'places/%' ORDER BY path")]

    def import_places(self, places):
        with self.lock, self.db:
            for place in places:
                path = "places/" + place["id"]
                row = self.db.execute("SELECT synced FROM documents WHERE path=?", (path,)).fetchone()
                if row is None or row[0]:
                    self._put(path, place, synced=1)

    def circle_memberships(self):
        return self.get("circle_memberships", [])

    def save_circle_membership(self, circle):
        with self.lock, self.db:
            circles = self.circle_memberships()
            circles = [item for item in circles if item.get('circle_id') != circle.get('circle_id')]
            circles.insert(0, circle)
            self._set('circle_memberships', circles[:20])

    def queue_circle_action(self, kind, circle_id, body, dedupe_key=None, expires_at=None):
        import time
        identifier = uuid4().hex
        with self.lock, self.db:
            if dedupe_key:
                self.db.execute('''INSERT INTO circle_outbox
                    (id,kind,circle_id,body,dedupe_key,created_at,expires_at,attempts)
                    VALUES (?,?,?,?,?,?,?,0) ON CONFLICT(dedupe_key) DO UPDATE SET
                    body=excluded.body,created_at=excluded.created_at,expires_at=excluded.expires_at,attempts=0''',
                    (identifier, kind, circle_id, json.dumps(body, allow_nan=False), dedupe_key,
                     time.time(), expires_at))
            else:
                self.db.execute('INSERT INTO circle_outbox VALUES (?,?,?,?,?,?,?,0)',
                    (identifier, kind, circle_id, json.dumps(body, allow_nan=False), None,
                     time.time(), expires_at))
            self.db.execute('DELETE FROM circle_outbox WHERE id IN (SELECT id FROM circle_outbox ORDER BY created_at DESC LIMIT -1 OFFSET 100)')
        return identifier

    def pending_circle_actions(self, limit=50):
        import time
        with self.lock, self.db:
            self.db.execute('DELETE FROM circle_outbox WHERE expires_at IS NOT NULL AND expires_at<=?', (time.time(),))
            return [(row[0], row[1], row[2], json.loads(row[3]), row[4]) for row in self.db.execute(
                'SELECT id,kind,circle_id,body,expires_at FROM circle_outbox ORDER BY created_at LIMIT ?', (limit,))]

    def retry_circle_action(self, identifier):
        with self.lock, self.db:
            self.db.execute('UPDATE circle_outbox SET attempts=attempts+1 WHERE id=?', (identifier,))

    def acknowledge_circle_action(self, identifier):
        with self.lock, self.db:
            self.db.execute('DELETE FROM circle_outbox WHERE id=?', (identifier,))

    def pending(self, limit=100):
        with self.lock:
            return [(p, json.loads(b), v) for p, b, v in self.db.execute(
                """SELECT path, body, version FROM documents WHERE synced=0 ORDER BY
                CASE WHEN path LIKE 'routes/%' THEN 0
                     WHEN path LIKE 'navigationSessions/%/locationUpdates/%' THEN 4
                     WHEN path LIKE 'navigationSessions/%' THEN 1
                     WHEN path LIKE 'devices/%' THEN 2 ELSE 3 END, rowid LIMIT ?""", (limit,))]

    def acknowledge(self, documents):
        with self.lock, self.db:
            self.db.executemany("UPDATE documents SET synced=1 WHERE path=? AND version=?", documents)

    def close(self):
        with self.lock:
            self.db.close()
