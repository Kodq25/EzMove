"""Validate and merge an explicit export of the Java app's local preferences."""
import json
from datetime import datetime, timezone


def import_legacy(store, raw):
    if len(raw.encode('utf-8')) > 256_000:
        raise ValueError('Legacy export is too large')
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get('format') != 'navapp-java-v1':
        raise ValueError('Expected a NavApp Java export')
    settings = data.get('settings', {})
    history = data.get('history', [])
    if not isinstance(settings, dict) or not isinstance(history, list) or len(history) > 1000:
        raise ValueError('Invalid settings or history')
    if 'auto_reroute' in settings and type(settings['auto_reroute']) is not bool:
        raise ValueError('auto_reroute must be true or false')
    rows = []
    for entry in history:
        if not isinstance(entry, dict):
            raise ValueError('Invalid history entry')
        query, timestamp = entry.get('query'), entry.get('timestampMs')
        if not isinstance(query, str) or not query.strip() or len(query) > 2000:
            raise ValueError('Invalid destination query')
        if type(timestamp) is not int or not 0 <= timestamp <= 253402300799000:
            raise ValueError('Invalid history timestamp')
        stamp = datetime.fromtimestamp(timestamp / 1000, timezone.utc).isoformat().replace('+00:00', 'Z')
        rows.append((query.strip().casefold(), query.strip(), stamp))
    # Validate the entire file before touching the database. Keep newer entries
    # and explicitly configured Python settings; repeated imports are harmless.
    with store.lock, store.db:
        for row in rows:
            store.db.execute('''INSERT INTO history VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET query=excluded.query, ts=excluded.ts
                WHERE excluded.ts > history.ts''', row)
        store.db.execute('DELETE FROM history WHERE key NOT IN (SELECT key FROM history ORDER BY ts DESC LIMIT 20)')
        if 'auto_reroute' in settings and store.get('auto_reroute') is None:
            store._set('auto_reroute', settings['auto_reroute'])
    return len(rows)
