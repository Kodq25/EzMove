"""Export local preferences from a debuggable Java install using Android's run-as.

Usage: python tools/export_java_data.py --adb PATH --serial emulator-5554 --stage
No root access, cloud identity changes, or removal of the original app is used.
"""
import argparse
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adb', default='adb')
    parser.add_argument('--serial', required=True)
    parser.add_argument('--output', type=Path, default=Path('navapp-java-export.json'))
    parser.add_argument('--stage', action='store_true')
    args = parser.parse_args()
    command = [args.adb, '-s', args.serial]

    def prefs(name):
        result = subprocess.run(command + ['exec-out', 'run-as', 'com.example.myapp',
                                'cat', f'shared_prefs/{name}.xml'], capture_output=True)
        if result.returncode:
            if b'No such file' in result.stderr:
                return ET.Element('map')
            raise RuntimeError('Cannot read Java app data. It must be installed and debuggable: ' +
                               result.stderr.decode(errors='replace').strip())
        return ET.fromstring(result.stdout)

    settings = prefs('app_settings')
    history = prefs('search_history_prefs')
    reroute = settings.find("boolean[@name='auto_reroute']")
    entry = history.find("string[@name='search_history']")
    data = {'format': 'navapp-java-v1',
            'settings': {'auto_reroute': reroute.get('value') == 'true'} if reroute is not None else {},
            'history': json.loads(entry.text) if entry is not None and entry.text else []}
    payload = json.dumps(data, ensure_ascii=False).encode('utf-8')
    args.output.write_bytes(payload)
    print(f'Export saved: {args.output}')
    if args.stage:
        subprocess.run(command + ['shell', 'run-as', 'com.example.navapppython', 'sh', '-c',
                                  "'cat > files/legacy-import.json'"], input=payload, check=True)
        print('Staged in Python app. Open Settings and tap Import Java history and settings.')


if __name__ == '__main__':
    main()
