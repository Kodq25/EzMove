"""SQLite storage for third-party API customers, keys, and usage."""
import hashlib
import secrets
import sqlite3
import threading
import time
import uuid

from fastapi import HTTPException


DEFAULT_SCOPES = ('routes:read', 'geocode:read')


def _hash_key(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


class APIStore:
    def __init__(self, path, clock=time.time):
        self.clock = clock
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA secure_delete=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS api_customers (
                id TEXT PRIMARY KEY, name TEXT NOT NULL,
                contact_email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                tier TEXT NOT NULL DEFAULT 'free', is_active INTEGER NOT NULL DEFAULT 1,
                created_at REAL NOT NULL, updated_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS api_keys (
                id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL REFERENCES api_customers(id) ON DELETE CASCADE,
                key_prefix TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE,
                scopes TEXT NOT NULL DEFAULT 'routes:read,geocode:read',
                rate_limit_per_min INTEGER NOT NULL DEFAULT 60,
                daily_quota INTEGER, is_active INTEGER NOT NULL DEFAULT 1,
                created_at REAL NOT NULL, last_used_at REAL);
            CREATE INDEX IF NOT EXISTS idx_api_keys_customer ON api_keys(customer_id, created_at);
            CREATE TABLE IF NOT EXISTS api_usage_logs (
                id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, api_key_id TEXT NOT NULL,
                endpoint TEXT NOT NULL, method TEXT NOT NULL, status_code INTEGER NOT NULL,
                response_time_ms REAL NOT NULL, ip_address TEXT, created_at REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_usage_customer ON api_usage_logs(customer_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_usage_key ON api_usage_logs(api_key_id, created_at);
            CREATE TABLE IF NOT EXISTS api_rate_events (
                api_key_id TEXT NOT NULL, created_at REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_api_rate_events ON api_rate_events(api_key_id, created_at);
        ''')
        self.db.commit()

    def create_customer(self, name, contact_email, tier='free'):
        now = self.clock()
        customer_id = str(uuid.uuid4())
        with self.lock, self.db:
            try:
                self.db.execute('INSERT INTO api_customers VALUES (?,?,?,?,?,?,?)',
                                (customer_id, name.strip(), contact_email.strip().lower(), tier, 1, now, now))
            except sqlite3.IntegrityError:
                raise HTTPException(409, 'A customer with that email already exists') from None
        return self.get_customer(customer_id)

    def get_customer(self, customer_id):
        with self.lock:
            row = self.db.execute('SELECT * FROM api_customers WHERE id=?', (customer_id,)).fetchone()
            return self._customer(row) if row else None

    def get_customer_by_email(self, email):
        with self.lock:
            row = self.db.execute('SELECT * FROM api_customers WHERE contact_email=?', (email.strip().lower(),)).fetchone()
            return self._customer(row) if row else None

    def list_customers(self):
        with self.lock:
            rows = self.db.execute('SELECT * FROM api_customers ORDER BY created_at DESC').fetchall()
            return [self._customer(row) for row in rows]

    def update_customer(self, customer_id, *, tier=None, is_active=None, name=None, contact_email=None):
        with self.lock, self.db:
            row = self.db.execute('SELECT * FROM api_customers WHERE id=?', (customer_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Customer not found')
            values = {'tier': tier if tier is not None else row['tier'],
                      'is_active': int(is_active) if is_active is not None else row['is_active'],
                      'name': name.strip() if name is not None else row['name'],
                      'contact_email': contact_email.strip().lower() if contact_email is not None else row['contact_email']}
            try:
                self.db.execute('''UPDATE api_customers SET tier=?,is_active=?,name=?,contact_email=?,updated_at=? WHERE id=?''',
                                (*values.values(), self.clock(), customer_id))
            except sqlite3.IntegrityError:
                raise HTTPException(409, 'A customer with that email already exists') from None
        return self.get_customer(customer_id)

    def create_api_key(self, customer_id, scopes=DEFAULT_SCOPES, rate_limit_per_min=60, daily_quota=None):
        customer = self.get_customer(customer_id)
        if not customer:
            raise HTTPException(404, 'Customer not found')
        if not customer['is_active']:
            raise HTTPException(409, 'Customer is inactive')
        now = self.clock()
        full_key = 'ezm_live_' + secrets.token_urlsafe(18)
        key_id = str(uuid.uuid4())
        prefix = full_key[:12]
        with self.lock, self.db:
            self.db.execute('''INSERT INTO api_keys
                (id,customer_id,key_prefix,key_hash,scopes,rate_limit_per_min,daily_quota,is_active,created_at,last_used_at)
                VALUES (?,?,?,?,?,?,?,?,?,NULL)''',
                (key_id, customer_id, prefix, _hash_key(full_key), ','.join(scopes), rate_limit_per_min,
                 daily_quota, 1, now))
        return {'key': full_key, 'prefix': prefix, 'id': key_id, 'created_at': now}

    def get_keys_for_customer(self, customer_id):
        with self.lock:
            rows = self.db.execute('SELECT * FROM api_keys WHERE customer_id=? ORDER BY created_at DESC', (customer_id,)).fetchall()
            return [self._api_key(row) for row in rows]

    def validate_key(self, full_key):
        if not isinstance(full_key, str) or not full_key.startswith('ezm_live_'):
            return None
        with self.lock:
            row = self.db.execute('''SELECT k.*, c.name AS customer_name,c.contact_email,c.tier,c.is_active AS customer_active,
                c.created_at AS customer_created_at,c.updated_at AS customer_updated_at
                FROM api_keys k JOIN api_customers c ON c.id=k.customer_id WHERE k.key_hash=?''',
                (_hash_key(full_key),)).fetchone()
            if not row or not row['is_active'] or not row['customer_active']:
                return None
            return {'customer': {'id': row['customer_id'], 'name': row['customer_name'],
                                 'contact_email': row['contact_email'], 'tier': row['tier'],
                                 'is_active': bool(row['customer_active']), 'created_at': row['customer_created_at'],
                                 'updated_at': row['customer_updated_at']},
                    'api_key': self._api_key(row)}

    def mark_used_and_check_limit(self, key, maximum):
        now = self.clock()
        with self.lock, self.db:
            self.db.execute('DELETE FROM api_rate_events WHERE created_at<=?', (now - 60,))
            count = self.db.execute('SELECT COUNT(*) FROM api_rate_events WHERE api_key_id=? AND created_at>?',
                                    (key['id'], now - 60)).fetchone()[0]
            if count >= maximum:
                oldest = self.db.execute('SELECT MIN(created_at) FROM api_rate_events WHERE api_key_id=?', (key['id'],)).fetchone()[0]
                retry = max(1, int(oldest + 60 - now + 0.999))
                raise HTTPException(429, 'Rate limit exceeded, try again later', headers={'Retry-After': str(retry)})
            self.db.execute('INSERT INTO api_rate_events VALUES (?,?)', (key['id'], now))
            self.db.execute('UPDATE api_keys SET last_used_at=? WHERE id=?', (now, key['id']))

    def log_usage(self, context, endpoint, method, status_code, response_time_ms, ip_address=None):
        if not context or context.get('is_legacy') or not context.get('api_key'):
            return
        with self.lock, self.db:
            self.db.execute('INSERT INTO api_usage_logs VALUES (?,?,?,?,?,?,?,?,?)',
                (str(uuid.uuid4()), context['customer_id'], context['api_key']['id'], endpoint,
                 method, status_code, response_time_ms, ip_address, self.clock()))

    def usage_stats(self, customer_id, start_date=None, end_date=None, group_by='day'):
        clauses = ['customer_id=?']
        params = [customer_id]
        if start_date is not None:
            clauses.append('created_at>=?'); params.append(start_date)
        if end_date is not None:
            clauses.append('created_at<?'); params.append(end_date)
        where = ' AND '.join(clauses)
        with self.lock:
            rows = self.db.execute(f'SELECT endpoint,created_at FROM api_usage_logs WHERE {where} ORDER BY created_at', params).fetchall()
        by_endpoint, by_day = {}, {}
        for row in rows:
            by_endpoint[row['endpoint']] = by_endpoint.get(row['endpoint'], 0) + 1
            if group_by == 'endpoint':
                continue
            if group_by == 'hour':
                label = time.strftime('%Y-%m-%dT%H:00:00Z', time.gmtime(row['created_at']))
            else:
                label = time.strftime('%Y-%m-%d', time.gmtime(row['created_at']))
            by_day[label] = by_day.get(label, 0) + 1
        return {'total_requests': len(rows), 'by_endpoint': by_endpoint,
                'by_day': [{'date': label, 'count': count} for label, count in sorted(by_day.items())]}

    def revoke_key(self, customer_id, key_id):
        with self.lock, self.db:
            cursor = self.db.execute('UPDATE api_keys SET is_active=0 WHERE id=? AND customer_id=?', (key_id, customer_id))
            if not cursor.rowcount:
                raise HTTPException(404, 'API key not found')
        return {'status': 'revoked', 'id': key_id}

    def cleanup(self):
        with self.lock, self.db:
            now = self.clock()
            self.db.execute('DELETE FROM api_usage_logs WHERE created_at<?', (now - 30 * 86400,))
            self.db.execute('DELETE FROM api_rate_events WHERE created_at<?', (now - 60,))

    @staticmethod
    def _customer(row):
        return {'id': row['id'], 'name': row['name'], 'contact_email': row['contact_email'],
                'tier': row['tier'], 'is_active': bool(row['is_active']),
                'created_at': row['created_at'], 'updated_at': row['updated_at']}

    @staticmethod
    def _api_key(row):
        return {'id': row['id'], 'customer_id': row['customer_id'], 'prefix': row['key_prefix'],
                'scopes': [scope for scope in row['scopes'].split(',') if scope],
                'rate_limit_per_min': row['rate_limit_per_min'], 'daily_quota': row['daily_quota'],
                'is_active': bool(row['is_active']), 'created_at': row['created_at'],
                'last_used_at': row['last_used_at']}

    def close(self):
        with self.lock:
            self.db.close()
