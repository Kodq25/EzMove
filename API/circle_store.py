"""SQLite state for no-login circles, SOS alerts, sponsored pins, and SMS audits."""
import hashlib
import secrets
import sqlite3
import threading
import time
import uuid

from fastapi import HTTPException
from PythonApp.navapp.geometry import distance, project
from PythonApp.navapp.models import Point


def _pin_hash(identifier, pin):
    return hashlib.sha256((identifier + ':' + pin).encode('ascii')).hexdigest()


class CircleStore:
    def __init__(self, path, clock=time.time):
        self.clock = clock
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA secure_delete=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS circles (
                id TEXT PRIMARY KEY, pin_hash TEXT NOT NULL, creator_device_id TEXT NOT NULL,
                name TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE IF NOT EXISTS circle_members (
                circle_id TEXT NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
                device_id TEXT NOT NULL, device_name TEXT, phone_number TEXT,
                sms_opt_in INTEGER NOT NULL DEFAULT 0, joined_at REAL NOT NULL,
                last_seen_at REAL, is_active INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY(circle_id,device_id));
            CREATE TABLE IF NOT EXISTS circle_trips (
                id TEXT PRIMARY KEY, circle_id TEXT NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
                device_id TEXT NOT NULL, destination_lat REAL, destination_lon REAL,
                destination_label TEXT, status TEXT NOT NULL DEFAULT 'active',
                started_at REAL NOT NULL, arrived_at REAL,
                off_route_alerted INTEGER NOT NULL DEFAULT 0,
                stopped_alerted INTEGER NOT NULL DEFAULT 0,
                last_lat REAL, last_lon REAL, last_movement_at REAL, last_update_at REAL);
            CREATE INDEX IF NOT EXISTS idx_circle_trips_active ON circle_trips(circle_id,status);
            CREATE TABLE IF NOT EXISTS sos_events (
                id TEXT PRIMARY KEY, circle_id TEXT NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
                device_id TEXT NOT NULL, latitude REAL, longitude REAL, accuracy REAL,
                timestamp REAL NOT NULL, message TEXT DEFAULT 'I need help',
                sms_sent INTEGER NOT NULL DEFAULT 0, acknowledged_by TEXT, acknowledged_at REAL,
                client_event_id TEXT,
                UNIQUE(circle_id,device_id,client_event_id));
            CREATE INDEX IF NOT EXISTS idx_circle_sos_active ON sos_events(circle_id,acknowledged_at,timestamp);
            CREATE TABLE IF NOT EXISTS business_pins (
                id TEXT PRIMARY KEY, claim_pin_hash TEXT NOT NULL,
                business_name TEXT NOT NULL, contact_email TEXT NOT NULL,
                latitude REAL NOT NULL, longitude REAL NOT NULL, category TEXT,
                label TEXT, detour_seconds INTEGER, is_active INTEGER NOT NULL DEFAULT 1,
                created_at REAL NOT NULL, last_claimed_at REAL);
            CREATE TABLE IF NOT EXISTS pin_impressions (
                id TEXT PRIMARY KEY, pin_id TEXT NOT NULL REFERENCES business_pins(id) ON DELETE CASCADE,
                device_id TEXT NOT NULL, shown_at REAL NOT NULL, detoured INTEGER NOT NULL DEFAULT 0);
            CREATE INDEX IF NOT EXISTS idx_pin_impressions ON pin_impressions(pin_id,device_id,shown_at);
            CREATE TABLE IF NOT EXISTS sms_log (
                id TEXT PRIMARY KEY, circle_id TEXT NOT NULL,
                event_type TEXT NOT NULL, recipient_phone TEXT NOT NULL,
                mnotify_message_id TEXT, status TEXT NOT NULL,
                created_at REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_sms_circle_time ON sms_log(circle_id,created_at);
            CREATE TABLE IF NOT EXISTS circle_limits (
                identity TEXT PRIMARY KEY, started REAL NOT NULL, count INTEGER NOT NULL);
        ''')
        self.db.commit()

    def _circle(self, circle_id):
        row = self.db.execute('SELECT * FROM circles WHERE id=?', (circle_id,)).fetchone()
        if not row or not row['is_active'] or row['expires_at'] <= self.clock():
            raise HTTPException(404, 'Circle not found or expired')
        return row

    def _member(self, circle_id, device_id):
        row = self.db.execute('''SELECT * FROM circle_members WHERE circle_id=? AND device_id=?
            AND is_active=1''', (circle_id, device_id)).fetchone()
        if not row:
            raise HTTPException(403, 'Join the circle before using it')
        return row

    def limit(self, identity, maximum, window=60):
        now = self.clock()
        row = self.db.execute('SELECT * FROM circle_limits WHERE identity=?', (identity,)).fetchone()
        count = row['count'] + 1 if row and row['started'] > now - window else 1
        started = row['started'] if row and row['started'] > now - window else now
        if count > maximum:
            raise HTTPException(429, 'Too many attempts. Wait before trying again.', headers={'Retry-After': str(window)})
        self.db.execute('INSERT OR REPLACE INTO circle_limits VALUES (?,?,?)', (identity, started, count))

    def create_circle(self, name, device_id, ttl_minutes, ip_address,
                      device_name=None, phone_number=None, sms_opt_in=False):
        with self.lock, self.db:
            self.limit('circle-create:' + ip_address, 10)
            now = self.clock()
            circle_id = 'circ_' + secrets.token_urlsafe(24)
            pin = f'{secrets.randbelow(10000):04d}'
            self.db.execute('INSERT INTO circles VALUES (?,?,?,?,?,?,1)',
                (circle_id, _pin_hash(circle_id, pin), device_id, name.strip(), now, now + ttl_minutes * 60))
            self.db.execute('''INSERT INTO circle_members
                (circle_id,device_id,device_name,phone_number,sms_opt_in,joined_at,last_seen_at,is_active)
                VALUES (?,?,?,?,?,?,?,1)''', (circle_id, device_id, (device_name or '').strip() or None,
                    phone_number if sms_opt_in else None, int(sms_opt_in), now, now))
            return {'circle_id': circle_id, 'pin': pin, 'expires_at': now + ttl_minutes * 60}

    def join_circle(self, circle_id, pin, device_id, device_name, phone_number, sms_opt_in, ip_address):
        with self.lock, self.db:
            self.limit(f'circle-join:{ip_address}:{circle_id}', 10)
            circle = self._circle(circle_id)
            digest = _pin_hash(circle_id, pin)
            if not secrets.compare_digest(circle['pin_hash'], digest):
                raise HTTPException(403, 'Invalid circle PIN')
            if self.db.execute('SELECT 1 FROM circle_members WHERE circle_id=? AND device_id=?',
                               (circle_id, device_id)).fetchone():
                raise HTTPException(409, 'This device already joined the circle')
            now = self.clock()
            self.db.execute('''INSERT INTO circle_members
                (circle_id,device_id,device_name,phone_number,sms_opt_in,joined_at,last_seen_at,is_active)
                VALUES (?,?,?,?,?,?,?,1)''', (circle_id, device_id, (device_name or '').strip() or None,
                    phone_number if sms_opt_in else None, int(sms_opt_in), now, now))
            return {'circle_id': circle_id, 'circle_name': circle['name'], 'device_id': device_id, 'joined_at': now}

    def members(self, circle_id, requester_device_id):
        with self.lock:
            self._circle(circle_id)
            self._member(circle_id, requester_device_id)
            result = []
            for row in self.db.execute('SELECT * FROM circle_members WHERE circle_id=? AND is_active=1 ORDER BY joined_at', (circle_id,)):
                phone = row['phone_number']
                masked = ('*' * max(0, len(phone) - 4) + phone[-4:]) if phone else None
                result.append({'device_id': row['device_id'], 'device_name': row['device_name'] or 'Circle member',
                    'phone_number': masked, 'sms_opt_in': bool(row['sms_opt_in']),
                    'joined_at': row['joined_at'], 'last_seen_at': row['last_seen_at']})
            return result

    def sms_recipients(self, circle_id):
        with self.lock:
            return [(r['device_id'], r['device_name'] or 'A circle member', r['phone_number'])
                    for r in self.db.execute('''SELECT device_id,device_name,phone_number FROM circle_members
                        WHERE circle_id=? AND is_active=1 AND sms_opt_in=1 AND phone_number IS NOT NULL''', (circle_id,))]

    def member_ids(self, circle_id):
        with self.lock:
            return [row[0] for row in self.db.execute(
                'SELECT device_id FROM circle_members WHERE circle_id=? AND is_active=1', (circle_id,))]

    def start_trip(self, circle_id, device_id, destination_lat, destination_lon, destination_label):
        with self.lock, self.db:
            circle = self._circle(circle_id)
            member = self._member(circle_id, device_id)
            now = self.clock()
            self.db.execute("UPDATE circle_trips SET status='cancelled' WHERE circle_id=? AND device_id=? AND status='active'",
                            (circle_id, device_id))
            trip_id = str(uuid.uuid4())
            self.db.execute('''INSERT INTO circle_trips
                (id,circle_id,device_id,destination_lat,destination_lon,destination_label,status,started_at,last_movement_at)
                VALUES (?,?,?,?,? ,?,'active',?,?)''',
                (trip_id, circle_id, device_id, destination_lat, destination_lon, destination_label,
                 now, now))
            self.db.execute('UPDATE circle_members SET last_seen_at=? WHERE circle_id=? AND device_id=?',
                            (now, circle_id, device_id))
            return {'id': trip_id, 'circle_id': circle_id, 'device_id': device_id,
                    'device_name': member['device_name'] or 'A circle member',
                    'destination': {'latitude': destination_lat, 'longitude': destination_lon,
                                    'label': destination_label or 'Destination'},
                    'status': 'active', 'started_at': now, 'expires_at': circle['expires_at']}

    def cancel_trip(self, circle_id, device_id):
        with self.lock, self.db:
            self._circle(circle_id)
            self._member(circle_id, device_id)
            cursor = self.db.execute("UPDATE circle_trips SET status='cancelled' WHERE circle_id=? AND device_id=? AND status='active'",
                                     (circle_id, device_id))
            return {'status':'cancelled' if cursor.rowcount else 'no_active_trip'}

    def update_trip_location(self, circle_id, device_id, latitude, longitude, timestamp, off_route=False):
        with self.lock, self.db:
            circle = self._circle(circle_id)
            member = self._member(circle_id, device_id)
            now = self.clock()
            if timestamp < now - 120 or timestamp > now + 5:
                raise HTTPException(422, 'Location update is stale or device time is incorrect')
            row = self.db.execute("SELECT * FROM circle_trips WHERE circle_id=? AND device_id=? AND status='active' ORDER BY started_at DESC LIMIT 1",
                                  (circle_id, device_id)).fetchone()
            if not row:
                raise HTTPException(404, 'No active trip for this device')
            if row['last_update_at'] and timestamp < row['last_update_at']:
                raise HTTPException(422, 'Out-of-order location update')
            last_move = row['last_movement_at'] or row['started_at']
            moved = row['last_lat'] is None or distance(Point(row['last_lat'], row['last_lon']), Point(latitude, longitude)) >= 25
            if moved:
                last_move = timestamp
            self.db.execute('''UPDATE circle_trips SET last_lat=?,last_lon=?,last_movement_at=?,last_update_at=?,
                stopped_alerted=CASE WHEN ? THEN 0 ELSE stopped_alerted END WHERE id=?''',
                (latitude, longitude, last_move, timestamp, int(moved), row['id']))
            self.db.execute('UPDATE circle_members SET last_seen_at=? WHERE circle_id=? AND device_id=?',
                            (now, circle_id, device_id))
            events = []
            if distance(Point(latitude, longitude), Point(row['destination_lat'], row['destination_lon'])) <= 50:
                self.db.execute("UPDATE circle_trips SET status='arrived',arrived_at=? WHERE id=?", (timestamp, row['id']))
                events.append(self._trip_event('trip_arrived', circle_id, device_id, member, row, timestamp))
            elif off_route and not row['off_route_alerted']:
                self.db.execute('UPDATE circle_trips SET off_route_alerted=1 WHERE id=?', (row['id'],))
                events.append(self._trip_event('off_route', circle_id, device_id, member, row, timestamp))
            return {'status': 'arrived' if events and events[0]['type'] == 'trip_arrived' else 'active',
                    'events': events, 'last_movement_at': last_move}

    @staticmethod
    def _trip_event(event_type, circle_id, device_id, member, trip, timestamp):
        return {'type': event_type, 'circle_id': circle_id, 'device_id': device_id,
                'device_name': member['device_name'] or 'A circle member',
                'destination_label': trip['destination_label'] or 'Destination',
                'latitude': trip['destination_lat'], 'longitude': trip['destination_lon'],
                'timestamp': timestamp}

    def stalled_trips(self):
        with self.lock, self.db:
            now = self.clock()
            rows = self.db.execute('''SELECT t.*,m.device_name FROM circle_trips t
                JOIN circles c ON c.id=t.circle_id
                JOIN circle_members m ON m.circle_id=t.circle_id AND m.device_id=t.device_id
                WHERE t.status='active' AND t.stopped_alerted=0 AND c.is_active=1 AND c.expires_at>?
                AND COALESCE(t.last_movement_at,t.started_at)<=?''', (now, now - 1200)).fetchall()
            events = []
            for row in rows:
                self.db.execute('UPDATE circle_trips SET stopped_alerted=1 WHERE id=?', (row['id'],))
                events.append({'type':'trip_stalled','circle_id':row['circle_id'],'device_id':row['device_id'],
                    'device_name':row['device_name'] or 'A circle member',
                    'destination_label':row['destination_label'] or 'Destination',
                    'latitude':row['last_lat'],'longitude':row['last_lon'],'timestamp':now})
            return events

    def trips(self, circle_id, requester_device_id):
        with self.lock:
            circle = self._circle(circle_id)
            self._member(circle_id, requester_device_id)
            rows = self.db.execute('''SELECT t.*,m.device_name FROM circle_trips t JOIN circle_members m
                ON m.circle_id=t.circle_id AND m.device_id=t.device_id WHERE t.circle_id=?
                AND t.status IN ('active','arrived') ORDER BY t.started_at DESC''', (circle_id,)).fetchall()
            return {'circle_id':circle_id, 'expires_at':circle['expires_at'], 'trips':[
                {'id':r['id'],'device_id':r['device_id'],'device_name':r['device_name'] or 'A circle member',
                 'destination':{'latitude':r['destination_lat'],'longitude':r['destination_lon'],
                                'label':r['destination_label'] or 'Destination'},
                 'status':r['status'],'started_at':r['started_at'],'arrived_at':r['arrived_at'],
                 'off_route_alerted':bool(r['off_route_alerted']),'stopped_alerted':bool(r['stopped_alerted'])}
                for r in rows]}

    def create_sos(self, circle_id, device_id, latitude, longitude, accuracy, message, client_event_id):
        with self.lock, self.db:
            self._circle(circle_id)
            member = self._member(circle_id, device_id)
            if client_event_id:
                old = self.db.execute('SELECT * FROM sos_events WHERE circle_id=? AND device_id=? AND client_event_id=?',
                                      (circle_id, device_id, client_event_id)).fetchone()
                if old:
                    return self._sos(old, member['device_name']), self.sms_recipients(circle_id), False
            now = self.clock()
            if self.sms_recipients(circle_id):
                self.limit(f'sos-sms:{device_id}', 5, 60)
            event_id = str(uuid.uuid4())
            self.db.execute('''INSERT INTO sos_events
                (id,circle_id,device_id,latitude,longitude,accuracy,timestamp,message,sms_sent,client_event_id)
                VALUES (?,?,?,?,?,?,?,?,0,?)''', (event_id, circle_id, device_id, latitude, longitude,
                accuracy, now, message.strip() or 'I need help', client_event_id))
            row = self.db.execute('SELECT * FROM sos_events WHERE id=?', (event_id,)).fetchone()
            return self._sos(row, member['device_name']), self.sms_recipients(circle_id), True

    @staticmethod
    def _sos(row, device_name):
        return {'id':row['id'],'type':'sos','circle_id':row['circle_id'],'device_id':row['device_id'],
                'device_name':device_name or 'A circle member','latitude':row['latitude'],
                'longitude':row['longitude'],'accuracy':row['accuracy'],'timestamp':row['timestamp'],
                'message':row['message'],'sms_sent':bool(row['sms_sent']),
                'acknowledged_by':row['acknowledged_by'],'acknowledged_at':row['acknowledged_at']}

    def active_sos(self, circle_id, requester_device_id):
        with self.lock:
            self._circle(circle_id)
            self._member(circle_id, requester_device_id)
            return [self._sos(row, row['device_name']) for row in self.db.execute('''
                SELECT s.*,m.device_name FROM sos_events s JOIN circle_members m
                ON m.circle_id=s.circle_id AND m.device_id=s.device_id
                WHERE s.circle_id=? AND s.acknowledged_at IS NULL ORDER BY s.timestamp DESC''', (circle_id,))]

    def acknowledge_sos(self, circle_id, sos_id, device_id):
        with self.lock, self.db:
            self._circle(circle_id)
            self._member(circle_id, device_id)
            row = self.db.execute('SELECT id FROM sos_events WHERE id=? AND circle_id=?', (sos_id, circle_id)).fetchone()
            if not row:
                raise HTTPException(404, 'SOS alert not found')
            self.db.execute('UPDATE sos_events SET acknowledged_by=?,acknowledged_at=? WHERE id=? AND acknowledged_at IS NULL',
                            (device_id, self.clock(), sos_id))
            return {'status':'acknowledged','sos_id':sos_id,'acknowledged_by':device_id}

    def mark_sos_sms(self, sos_id, sent):
        with self.lock, self.db:
            if sent:
                self.db.execute('UPDATE sos_events SET sms_sent=1 WHERE id=?', (sos_id,))

    def begin_sms(self, circle_id, event_type, phone):
        with self.lock, self.db:
            now = self.clock()
            minute = self.db.execute('SELECT COUNT(*) FROM sms_log WHERE circle_id=? AND created_at>?',
                                      (circle_id, now - 60)).fetchone()[0]
            day = self.db.execute('SELECT COUNT(*) FROM sms_log WHERE circle_id=? AND created_at>?',
                                  (circle_id, now - 86400)).fetchone()[0]
            allowed = minute < 10 and day < 100
            log_id = str(uuid.uuid4())
            self.db.execute('INSERT INTO sms_log VALUES (?,?,?,?,?,?,?)',
                (log_id, circle_id, event_type, phone, None, 'pending' if allowed else 'failed', now))
            return log_id if allowed else None

    def finish_sms(self, log_id, status, message_id=None):
        with self.lock, self.db:
            self.db.execute('UPDATE sms_log SET status=?,mnotify_message_id=? WHERE id=?',
                            (status, message_id, log_id))

    def create_pin(self, business_name, contact_email, latitude, longitude, category, label, detour_seconds, ip_address):
        with self.lock, self.db:
            self.limit('pin-create:' + ip_address, 5, 3600)
            pin_id = 'pin_' + secrets.token_urlsafe(18)
            claim_pin = f'{secrets.randbelow(10000):04d}'
            now = self.clock()
            self.db.execute('INSERT INTO business_pins VALUES (?,?,?,?,?,?,?,?,?,1,?,NULL)',
                (pin_id, _pin_hash(pin_id, claim_pin), business_name.strip(), contact_email.strip().lower(),
                 latitude, longitude, category, label or business_name, detour_seconds, now))
            return {'pin_id':pin_id,'claim_pin':claim_pin,'created_at':now}

    def manage_pin(self, pin_id, claim_pin, updates, ip_address):
        with self.lock, self.db:
            self.limit(f'pin-manage:{ip_address}:{pin_id}', 10)
            row = self.db.execute('SELECT * FROM business_pins WHERE id=?', (pin_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Business pin not found')
            if not secrets.compare_digest(row['claim_pin_hash'], _pin_hash(pin_id, claim_pin)):
                raise HTTPException(403, 'Invalid business claim PIN')
            allowed = {'business_name','contact_email','latitude','longitude','category','label','detour_seconds','is_active'}
            values = {k:v for k,v in updates.items() if k in allowed and v is not None}
            if 'business_name' in values: values['business_name'] = values['business_name'].strip()
            if 'contact_email' in values: values['contact_email'] = values['contact_email'].strip().lower()
            if 'label' in values and not values['label']: values['label'] = row['business_name']
            if values:
                assignments = ','.join(f'{key}=?' for key in values)
                self.db.execute(f'UPDATE business_pins SET {assignments},last_claimed_at=? WHERE id=?',
                                (*values.values(), self.clock(), pin_id))
            else:
                self.db.execute('UPDATE business_pins SET last_claimed_at=? WHERE id=?', (self.clock(), pin_id))
            return self.public_pin(self.db.execute('SELECT * FROM business_pins WHERE id=?', (pin_id,)).fetchone())

    @staticmethod
    def public_pin(row):
        return {'pin_id':row['id'],'business_name':row['business_name'],'label':row['label'],
                'category':row['category'],'latitude':row['latitude'],'longitude':row['longitude'],
                'detour_seconds':row['detour_seconds'],'is_active':bool(row['is_active']),
                'created_at':row['created_at']}

    def nearby_pins(self, route_points, radius_meters):
        if not route_points:
            return []
        with self.lock:
            rows = self.db.execute('SELECT * FROM business_pins WHERE is_active=1').fetchall()
            results = []
            for row in rows:
                point = Point(row['latitude'], row['longitude'])
                nearest = min((project(point, a, b)[0] for a, b in zip(route_points, route_points[1:])), default=distance(point, route_points[0]))
                if nearest <= radius_meters:
                    item = self.public_pin(row)
                    item['distance_from_route_meters'] = round(nearest)
                    results.append(item)
            return sorted(results, key=lambda item: (item['distance_from_route_meters'], item['detour_seconds'] or 0))[:25]

    def impression(self, pin_id, device_id, detoured=False):
        with self.lock, self.db:
            row = self.db.execute('SELECT id FROM business_pins WHERE id=? AND is_active=1', (pin_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Business pin not found')
            now = self.clock()
            last = self.db.execute('''SELECT id FROM pin_impressions WHERE pin_id=? AND device_id=? AND shown_at>?''',
                                   (pin_id, device_id, now - 3600)).fetchone()
            if last:
                if detoured:
                    self.db.execute('UPDATE pin_impressions SET detoured=1 WHERE id=?', (last['id'],))
                return {'status':'already_recorded'}
            self.db.execute('INSERT INTO pin_impressions VALUES (?,?,?,?,?)',
                (str(uuid.uuid4()), pin_id, device_id, now, int(detoured)))
            return {'status':'recorded'}

    def cleanup(self):
        with self.lock, self.db:
            now = self.clock()
            self.db.execute('DELETE FROM circles WHERE expires_at<=?', (now,))
            self.db.execute('DELETE FROM circle_limits WHERE started<?', (now - 7200,))
            self.db.execute('DELETE FROM pin_impressions WHERE shown_at<?', (now - 90 * 86400,))
            self.db.execute('DELETE FROM sms_log WHERE created_at<?', (now - 90 * 86400,))

    def close(self):
        with self.lock:
            self.db.close()
