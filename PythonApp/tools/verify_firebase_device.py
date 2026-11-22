"""Check an installed debug app's synced private record against two accounts.

Run from PythonApp after stopping the app. Copies its SQLite database to a
temporary directory; never prints tokens or changes the device database.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from navapp.storage import Store
from navapp.cloud import FirebaseSync
from navapp.services import request_json, ServiceError


def read_retry(*args, **kwargs):
    for attempt in range(3):
        try:
            return request_json(*args, **kwargs)
        except ServiceError as error:
            if getattr(error.__cause__, 'code', None) or attempt == 2:
                raise
            time.sleep(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adb', required=True)
    parser.add_argument('--serial', required=True)
    args = parser.parse_args()
    adb = [args.adb, '-s', args.serial]
    cfg = json.loads(Path('config.json').read_text())['firebase']
    report = {}
    with tempfile.TemporaryDirectory() as folder:
        for name in ('navapp.db', 'navapp.db-wal'):
            result = subprocess.run(adb + ['exec-out', 'run-as', 'com.example.navapppython',
                                          'cat', 'files/' + name], capture_output=True)
            if result.returncode == 0:
                Path(folder, name).write_bytes(result.stdout)
        store, second = Store(Path(folder, 'navapp.db')), Store(':memory:')
        owner = FirebaseSync(store, cfg['api_key'], cfg['project_id'], transport=read_retry)
        other = FirebaseSync(second, cfg['api_key'], cfg['project_id'])
        try:
            assert store.get(owner.auth_key), 'App has not authenticated'
            report['stage'] = 'owner authentication'
            owner.authenticate()
            paths = [r[0] for r in store.db.execute('SELECT path FROM documents WHERE synced=1')]
            report['app_acknowledged_records'] = len(paths)
            path = next(p for p in paths if p.startswith('devices/'))
            report['stage'] = 'owner document read'
            doc = read_retry(owner.url + '/' + path, headers={'Authorization': 'Bearer ' + owner.token})
            assert doc['fields']['ownerUid']['stringValue'] == owner.uid
            report['owner_read_and_owner_uid'] = 'passed'
            report['stage'] = 'second account authentication'
            other.authenticate()
            headers = {'Authorization': 'Bearer ' + other.token}
            for label, url, payload in (
                ('cross_account_private_read', other.url + '/' + path, None),
                ('cross_account_private_update', other.url + ':commit',
                 {'writes': [{'update': {'name': doc['name'], 'fields': doc['fields']}}]}),
            ):
                report['stage'] = label
                try:
                    read_retry(url, payload, headers=headers)
                except ServiceError as error:
                    assert getattr(error.__cause__, 'code', None) == 403, str(error)
                    report[label] = 'correctly denied'
                else:
                    raise AssertionError(label + ' unexpectedly allowed')
            report['result'] = 'passed'
        except Exception as error:
            report['result'] = 'failed'
            report['reason'] = str(error).replace(cfg['api_key'], '[key]')
        finally:
            if other.token:
                try:
                    read_retry('https://identitytoolkit.googleapis.com/v1/accounts:delete?' +
                               urlencode({'key': cfg['api_key']}), {'idToken': other.token})
                    report['second_test_account_removed'] = True
                except ServiceError:
                    report['second_test_account_removed'] = False
            store.close()
            second.close()
    Path('bin/firebase-ownership-validation.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    return 0 if report['result'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
