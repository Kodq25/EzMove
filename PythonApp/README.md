# NavApp — Python Android migration

The Python application lives here. `../JAvaApp` remains the original reference app.
The entry point is `main.py`; the converted `MapViewModel` is in
`navapp/viewmodel.py`. This is a Kivy Android application, not a Flask website.

## Run a desktop preview on Windows

From the repository root, using the existing Python 3.12 environment:

```powershell
.venv\Scripts\python.exe -m pip install -r PythonApp\requirements.txt
.venv\Scripts\python.exe PythonApp\main.py
```

Enter a preview origin such as `4.9015, -1.7558`, press **Set preview location**,
then search a place or coordinates such as `4.8977, -1.7550`. Android uses GPS
instead of this preview control. Preview coordinates are simulated, not a GPS fix.

## Android build

Build on Linux or WSL2, from its Linux filesystem. The included configuration
targets Android API 36, minimum API 24, ARM64 and 32-bit ARM, using NDK 29 and the
python-for-android `develop` branch. This matches the current Buildozer guidance
for Ubuntu 26.04 / Python 3.14. The moving toolchain branch should be pinned to
a verified commit before release.

On Ubuntu, install the dependencies in the official
[Buildozer installation guide](https://buildozer.readthedocs.io/en/latest/installation/),
including OpenJDK 17, a compiler toolchain, Python venv, autoconf, automake,
libtool, pkg-config, CMake, libffi/SSL/zlib headers, zip and unzip. Then:

```bash
python3 -m venv ~/navapp-build-env
source ~/navapp-build-env/bin/activate
pip install git+https://github.com/kivy/buildozer legacy-cgi setuptools cython==0.29.34
mkdir -p ~/navapp-python-build
cp -r /mnt/d/Projects/NavApp/PythonApp/. ~/navapp-python-build/
cd ~/navapp-python-build
buildozer -v android debug
```

The APK is produced in `bin/`. Install it on an ARM64 Android phone using
`adb install -r <apk-path>`. The application ID is `com.example.navapppython`,
so it installs alongside the Java app. Its private data is separate; Java
SharedPreferences/history are migrated only through an explicit export/import.

On this machine, the dedicated WSL build workspace is
`/home/kodaq/navapp-python-build` and the tool environment is
`/home/kodaq/navapp-build-env`. `build.log` in that workspace records the build.

If Git or Apache archive downloads fail, the prepared workspace also supports
`bash build_wsl.sh`. It selects the validated sources under `toolchain/`, including
`python-for-android-develop` and `apache-ant-1.10.18`, and reuses installed SDK
packages. The `APP_P4A_SOURCE_DIR` and `APP_ANDROID_ANT_PATH` environment variables
override those build settings without hard-coding machine paths in the spec.
`tools/install_sdk_packages.py` can recover SDK package downloads from Google's
alternate `dl-ssl.google.com` hostname, checking sizes and SHA-1 values against
Google's SDK repository metadata before extraction. Stop sdkmanager before using
that recovery tool. The `toolchain/` and `tools/` directories are excluded from the APK.

Gradle still packages the Android launcher and embedded Python runtime into an
APK. Converting application logic to Python does not remove that packaging step.
For an independently downloaded `gradle-8.14.3-all.zip`, run this inside WSL:

```bash
python3 tools/cache_gradle.py /path/to/gradle-8.14.3-all.zip
bash build_wsl.sh
```

The helper checks the SHA-256 from the toolchain's Gradle wrapper configuration
and ZIP integrity before populating the wrapper cache. `build_wsl.sh` also uses
locally cached wheels under `toolchain/wheelhouse` when that directory exists.

## Features and behavior

- Search by place name or validated latitude/longitude; shortest-distance driving
  alternative from OSRM, retaining the original route-selection behavior.
- HTTPS map tiles, route line, destination pin, current location and GPS bearing.
  A foreground compass rotates the direction marker even when stationary.
  Follow mode rotates the map along the route; North up restores a fixed map.
- Precise Android location permission request, foreground GPS updates, manual
  panning and a **Follow me** control. GPS stops on pause and restarts on resume.
  There is no background location service or voice turn-by-turn guidance.
- Remaining distance/ETA and off-route rerouting. Remaining distance is estimated
  from the fraction of the route geometry left. ETA is proportional to that
  distance, not a live-traffic prediction.
- Recent searches (20 entries), per-item deletion, settings, saved places, and
  optional shared places through Firebase.
- SQLite device identity, route/session storage and location logs. Routes and
  active sessions survive process restarts. **End navigation** explicitly closes
  the session; merely switching screens or pausing does not.
- Local data works without Firebase. New routes, uncached map tiles and place
  searches still require internet. This is not a downloadable offline-map app.

The UI screens and storage run on the main thread; network calls run in workers,
and results enter Kivy through `Clock`. Android APIs are isolated in `navapp/gps.py`.

## Bugs addressed from the Java implementation

| Original issue | Python behavior |
| --- | --- |
| An in-flight route caused a new destination to be dropped | Request generations ensure only the newest result can apply |
| Off-route detection measured only vertices | Projects onto line segments, including sparse route geometry |
| Normal progress looked like a shorter route | Reroutes only for a measured deviation; no comparison with original total distance |
| Route errors cleared the previous route and were swallowed | Keeps the working route and displays the failure |
| Route/session/device writes could partially succeed locally | Single SQLite transaction before activating a route |
| A device-read failure created a new anonymous identity | Stable local identity; cloud refresh failures never create a replacement account |
| Reroutes changed only the visible line | Persists new route, session route ID and recalculation count |
| Stopping location updates ended navigation | Separates GPS lifecycle from session lifecycle |
| Bad coordinates and poor accuracy could corrupt progress | Rejects nonfinite/out-of-range coordinates and avoids progress/rerouting with poor accuracy |

Projection uses a local planar approximation for individual road segments.
Complex self-intersections and parallel roads can still need a dedicated map
matching service. This is a navigation baseline, not a tested safety-critical
turn-by-turn product.

## Import data from the Java app

For an installed **debuggable** Java app, export its local search history and
rerouting preference with Android's `run-as`:

```powershell
.venv\Scripts\python.exe PythonApp\tools\export_java_data.py --adb "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" --serial emulator-5554 --stage
```

The Settings import interface has been removed. Export staging alone does not
import data; the developer migration API `navapp.migration.import_legacy` remains
available for controlled migrations. Imports are
transactional and repeatable, retain newer searches and existing Python settings,
and keep the latest 20 history entries. The original app is not modified.
Non-debuggable installs require an export from the original app; this tool does
not bypass Android's private-data protection. Cloud route/session records and
cloud identities are not part of this local export and require trusted server
migration if needed. Neither app's identifiers are reassigned by the importer.

## Firebase configuration

The repository does not contain a Firebase project configuration. To connect one:

1. Copy `config.example.json` to `config.json` in this folder.
2. Set `firebase.api_key` to the project's Firebase client API key and
   `firebase.project_id` to its project ID. Do not put service-account private keys
   in an Android package.
3. Enable Anonymous sign-in in Firebase Authentication and create the Firestore
   database. Review and deploy `firestore.rules` for the target project. These
   rules are provided but have **not** been deployed by this migration.
4. Rebuild the APK to include the configuration. Settings no longer exposes cloud
   sharing controls. Existing sync preferences are preserved; new installations
   default to sync disabled. Configuration alone does not enable uploads.

The REST client uses Firebase ID tokens and refresh tokens, so Firestore security
rules apply. Tokens are stored in app-private SQLite; Android backup is disabled.
Writes use idempotent document IDs and a versioned pending queue; network failures
keep changes for retry. Dependency ordering sends routes before sessions and GPS
logs. Shared places are polled every 15 seconds while foregrounded, rather than
using the Java realtime listener. Disabling sync stops future sync jobs; an
already-running upload may finish. Previously saved local records are included
when sync is enabled.

Collections retain `devices`, `routes`, `navigationSessions`, `places`, and
`navigationSessions/{id}/locationUpdates`. New documents add `ownerUid` for access
control. Existing shared places are readable when the project's rules permit it.
Existing private Java documents without `ownerUid` need a separate, trusted
migration if they must be carried over. The supplied rules do not grant anonymous
clients access to somebody else's private history. Sample data is not seeded into
the user's cloud database.

The Firebase adapter is covered with mocked REST tests; real authentication,
Firestore rules and synchronization need validation against your configured
project. Large route geometries may exceed Firestore's document limit and will
remain pending with a visible sync error.

## Service configuration

Service addresses are developer configuration and are no longer editable in
Settings. Settings contains appearance, distance units and automatic rerouting. Defaults use the public OSRM, Nominatim and OpenStreetMap tile services.
Searches are user-triggered, cached and serialized at no more than one request
per 1.1 seconds on a device. The Nominatim public-service limit applies across
the whole app's users; use an appropriate hosted service or shared rate-limited
proxy before a broader rollout. No autocomplete or bulk tile download is used.
Map tiles are cached in app-private storage and attribution remains visible.

## Verification

Latest validation is recorded in [VALIDATION.md](VALIDATION.md), including the
current APK hash and outstanding device/cloud checks. The results below describe
the earlier 2026-11-07 baseline, not the current APK:

- 32 unit/regression tests passed under Python 3.12.
- The Kivy desktop UI smoke test passed.
- A live OSRM request near Takoradi returned 32 points, 1,029.7 metres and
  111.2 seconds. After switching networks, a live Nominatim search for
  `Takoradi Market Circle` also succeeded.
- Android debug APK rebuilt successfully in Ubuntu/WSL on 2026-11-07:
  `bin/navapppython-1.0.0-arm64-v8a-debug.apk` (ARM64, Android API 24+).
  Python 3.14.2, SDL2, PyJNIus and Kivy 2.3.1 compiled successfully. APK ZIP
  integrity, v2 signature, manifest permissions/API levels, native ABI and
  packaged Python bytecode modules were verified. This is a debug build.
  SHA-256: `49b2743dd372725e334d284884a53d0ebdbe89a5bc6babd107a989bb2cd774cd`.
- Android 16 emulator (x86_64 with ARM64 translation): installation, startup,
  precise permission prompt, simulated GPS, live map tiles, a 1.03 km OSRM route,
  background/resume, force-stop/relaunch session recovery and simulated arrival
  exercised successfully. Real-phone GPS and Firebase remain unverified.
- Emulator testing exposed and fixed a missing tile-cache directory, system-bar
  overlap on Android 15+, and Plyer 2.1.0's missing batched-location callback.
  `navapp/android_location.py` adapts the listener without modifying installed
  dependencies. Missing accuracy is treated conservatively; missing bearing and
  speed are not reported as zero.
- The original Java project is retained until the Python Android replacement
  passes build and device validation. Passing desktop tests alone does not
  establish Android feature parity or justify deleting the original project.

From this folder:

```powershell
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
..\.venv\Scripts\python.exe tests\smoke_ui.py
```

The unit suite does not require Kivy or internet. It covers route-response races,
late callbacks, sparse geometry, malformed inputs, transactional rollback, cloud
retry/refresh behavior, progress, rerouting, arrival and restored sessions.
The UI smoke test requires a graphical desktop, uses temporary storage and fake
network services, and exercises all screens and the navigation lifecycle.

Before release, test on a real Android device: allow/deny precise location,
disable/re-enable GPS, background/resume, process kill/restart, move off route,
change destinations while loading, lose network connectivity, verify tile/route
rendering, and validate Firebase rules and ownership with two separate installs.
No physical Android device is connected to this workspace.

## Implementation references

- [Kivy MapView](https://kivy-garden.github.io/mapview/mapview.html)
- [Plyer hardware APIs](https://plyer.readthedocs.io/en/latest/)
- [python-for-android Android APIs](https://python-for-android.readthedocs.io/en/latest/apis.html)
- [OSRM route API](https://project-osrm.org/docs/v5.24.0/api/)
- [Firebase Authentication REST API](https://firebase.google.com/docs/reference/rest/auth)
- [Firestore REST and authentication](https://firebase.google.com/docs/firestore/use-rest-api)
- [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/)
- [OpenStreetMap tile policy](https://operations.osmfoundation.org/policies/tiles/)

## Follow Me

The Route screen has **Center** for map centering and **Follow Me** for explicit
location sharing. Configure `follow_api_url` with a reachable HTTPS backend and
use the existing Firebase project. See [setup, privacy and test status](../API/FOLLOW_ME.md).
Without that configuration, the app shows a setup message and shares no location.
