"""Short-lived sharing sessions. Only the latest location is retained."""
import hashlib
import secrets
import sqlite3
import threading
import time
from fastapi import HTTPException


class SharingStore:
    def __init__(self, path, clock=time.time):
        self.clock = clock
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA secure_delete=ON')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS live_sessions (
                id TEXT PRIMARY KEY, key_hash TEXT UNIQUE NOT NULL, host TEXT NOT NULL,
                created REAL NOT NULL, expires REAL NOT NULL,
                latitude REAL, longitude REAL, accuracy REAL, updated REAL);
            CREATE TABLE IF NOT EXISTS live_members (
                session TEXT REFERENCES live_sessions(id) ON DELETE CASCADE,
                uid TEXT, revoked INTEGER NOT NULL DEFAULT 0, seen REAL NOT NULL,
                PRIMARY KEY(session,uid));
            CREATE TABLE IF NOT EXISTS live_limits (
                identity TEXT PRIMARY KEY, started REAL NOT NULL, count INTEGER NOT NULL);
        ''')
        self.db.commit()

    def cleanup(self):
        with self.lock, self.db:
            now = self.clock()
            self.db.execute('DELETE FROM live_sessions WHERE expires<=?', (now,))
            self.db.execute('UPDATE live_sessions SET latitude=NULL,longitude=NULL,accuracy=NULL,updated=NULL WHERE updated<?', (now-20,))
            self.db.execute('DELETE FROM live_limits WHERE started<?', (now-120,))

    def limit(self, uid, action, maximum):
        with self.lock, self.db:
            self.cleanup()
            identity = action + ':' + uid
            now = self.clock()
            row = self.db.execute('SELECT * FROM live_limits WHERE identity=?',(identity,)).fetchone()
            count = row['count']+1 if row and row['started']>now-60 else 1
            started = row['started'] if row and row['started']>now-60 else now
            if count > maximum:
                raise HTTPException(429,'Too many attempts. Please wait.',headers={'Retry-After':'60'})
            self.db.execute('INSERT OR REPLACE INTO live_limits VALUES (?,?,?)',(identity,started,count))

    def session(self, sid, uid, host_only=False):
        self.cleanup()
        row = self.db.execute('SELECT * FROM live_sessions WHERE id=?',(sid,)).fetchone()
        if not row:
            raise HTTPException(404,'Sharing ended or expired')
        if row['host'] != uid:
            member = self.db.execute('SELECT * FROM live_members WHERE session=? AND uid=?',(sid,uid)).fetchone()
            if host_only or not member or member['revoked']:
                raise HTTPException(403,'Access revoked or not authorized')
        return row

    def create(self, uid, minutes):
        with self.lock, self.db:
            self.limit(uid,'create',5)
            # One sharing session per host; creating another revokes the old key.
            self.db.execute('DELETE FROM live_sessions WHERE host=?',(uid,))
            sid, key, now = secrets.token_urlsafe(18), secrets.token_urlsafe(16), self.clock()
            self.db.execute('INSERT INTO live_sessions(id,key_hash,host,created,expires) VALUES (?,?,?,?,?)',
                            (sid,hashlib.sha256(key.encode()).hexdigest(),uid,now,now+minutes*60))
            return {'id':sid,'key':key,'created_at':now,'expires_at':now+minutes*60,'status':'active'}

    def join(self, uid, key):
        # Commit rate-limit accounting even when the key is invalid.
        self.limit(uid,'join',5)
        with self.lock, self.db:
            row=self.db.execute('SELECT * FROM live_sessions WHERE key_hash=?',(hashlib.sha256(key.encode()).hexdigest(),)).fetchone()
            if not row: raise HTTPException(404,'Invalid or expired sharing key')
            if row['host']==uid: raise HTTPException(409,'You cannot follow yourself')
            member=self.db.execute('SELECT * FROM live_members WHERE session=? AND uid=?',(row['id'],uid)).fetchone()
            if member and member['revoked']: raise HTTPException(403,'Access revoked')
            count=self.db.execute('SELECT count(*) FROM live_members WHERE session=?',(row['id'],)).fetchone()[0]
            if not member and count>=20: raise HTTPException(409,'Session follower limit reached')
            self.db.execute('INSERT OR REPLACE INTO live_members VALUES (?,?,0,?)',(row['id'],uid,self.clock()))
            return {'id':row['id'],'expires_at':row['expires'],'status':'active'}

    def update(self, sid, uid, fix):
        with self.lock, self.db:
            existing=self.session(sid,uid,True)
            now=self.clock()
            if fix['captured_at'] < now-20 or fix['captured_at'] > now+5:
                raise HTTPException(422,'Location fix is stale or device clock is incorrect')
            if existing['updated'] is not None and fix['captured_at'] < existing['updated']:
                raise HTTPException(422,'Out-of-order location fix')
            self.db.execute('UPDATE live_sessions SET latitude=?,longitude=?,accuracy=?,updated=? WHERE id=?',
                            (fix['latitude'],fix['longitude'],fix['accuracy'],fix['captured_at'],sid))
            return {'status':'active'}

    def read(self,sid,uid):
        with self.lock, self.db:
            row=self.session(sid,uid)
            host=row['host']==uid
            if not host:
                self.db.execute('UPDATE live_members SET seen=? WHERE session=? AND uid=?',(self.clock(),sid,uid))
            followers=[{'id':r['uid'],'connected':r['seen']>self.clock()-20}
                       for r in self.db.execute('SELECT * FROM live_members WHERE session=? AND revoked=0',(sid,))] if host else []
            location=None if row['updated'] is None else {k:row[k] for k in ('latitude','longitude','accuracy','updated')}
            return {'id':sid,'status':'active','expires_at':row['expires'],'location':location,'followers':followers}

    def stop(self,sid,uid):
        with self.lock,self.db:
            self.session(sid,uid,True)
            self.db.execute('DELETE FROM live_sessions WHERE id=?',(sid,))
            return {'status':'ended'}

    def pause(self,sid,uid):
        with self.lock,self.db:
            self.session(sid,uid,True)
            self.db.execute('UPDATE live_sessions SET latitude=NULL,longitude=NULL,accuracy=NULL,updated=NULL WHERE id=?',(sid,))
            return {'status':'paused'}

    def leave(self,sid,uid):
        with self.lock,self.db:
            self.session(sid,uid)
            self.db.execute('DELETE FROM live_members WHERE session=? AND uid=? AND revoked=0',(sid,uid))
            return {'status':'left'}

    def revoke(self,sid,uid,follower):
        with self.lock,self.db:
            self.session(sid,uid,True)
            self.db.execute('UPDATE live_members SET revoked=1 WHERE session=? AND uid=?',(sid,follower))
            key=secrets.token_urlsafe(16)
            self.db.execute('UPDATE live_sessions SET key_hash=? WHERE id=?',(hashlib.sha256(key.encode()).hexdigest(),sid))
            return {'status':'revoked','key':key}

    def close(self):
        with self.lock: self.db.close()
