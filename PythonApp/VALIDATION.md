# Validation â€” updated 2026-11-15

Canonical workspace: `D:\Projects\NavApp`. Do not edit the stale C: copy.

## Firebase configuration â€” 2026-11-13

- Project `ezmove-b6da2` configured in ignored `config.json`; the example template
  contains no project-specific values.
- Live anonymous sign-in and refresh-token authentication passed.
- After the rules were published, authenticated Firestore places read passed;
  the same read without authentication was correctly denied. The earlier HTTP
  403 blocker is resolved.
- The temporary test authentication account was deleted; no cloud documents or
  user GPS/history records were uploaded by this check.

### Installed-app sync checks â€” 2026-11-13

- Installed the Firebase-configured debug APK on `emulator-5554` and enabled sync.
  The UI reported 20 records synced; the device database acknowledged 23 records.
  These uploads include the emulator's simulated navigation records.
- Read the synced device document using its owning account and verified `ownerUid`.
- A second anonymous account was correctly denied both reading and overwriting
  that private document. The second account was removed afterward.
- Disabled emulator Wi-Fi/mobile data: the UI reported changes retained for retry.
  After restoring connectivity, the UI returned to connected with zero pending
  records reported for the next batch. Existing navigation was retained.
- Evidence: `bin/firebase-ownership-validation.json`, `firebase-sync.png`,
  `firebase-offline.png`, `firebase-reconnected.png`.
- One host-side verification request timed out; retrying the verification passed.

## Automated checks

- 35 unit/regression tests pass (Python 3.12), including compass shutdown,
  heading calculations, repeatable import and atomic rejection of bad imports.
- Desktop Kivy UI smoke passes: all screens, route rendering, map rotation,
  North up, compass marker, import action, history, places and navigation lifecycle.
- Android private-file staging and JSON read-back pass with an empty migration
  fixture, without modifying history or settings.

Logs and screenshots are under `bin/` (ignored by Git).

## Current APK

### Signed release (2026-11-15)

- `bin/navapppython-1.0.0-arm64-v8a-release.apk` built successfully with release
  lint enabled, using Windows Java 21/Gradle 8.14.3 and the WSL-compiled ARM64 assets.
- Manifest is not debuggable. APK ZIP integrity and bundled Firebase configuration
  match verified. APK Signature Schemes v2/v3 and 16 KB ZIP alignment verified.
- SHA-256: `4395c7e33667ec839da6bbe5c66a9b2eb90ad230b73ebb7756221f426523218c`.
- All 35 regression tests passed again on 2026-11-15.
- Signing key/password are outside the repository; see `RELEASE.md` for backup
  locations and repeatable packaging/signing instructions.

### Installed debug baseline

- `bin/navapppython-1.0.0-arm64-v8a-debug.apk`, rebuilt with Firebase configuration
  on 2026-11-13. ZIP integrity and bundled configuration equality verified.
  Android runtime checks below used the 2026-11-12 build before cloud configuration.
- APK Signature Scheme v2 verified with Android SDK `apksigner`.
- SHA-256: `80e57b7ba437611fc312d8cdaa5e091d2f1c2cf135cb158c0c6cd9558e5dcc3b`.
- Includes compass cleanup fix, compass worker thread, map rotation, Java import
  screen and root Back task-background behavior. This is a debug build.

## Crash fixed during validation

Android aborted with `JNI DETECTED ERROR IN APPLICATION` when compass cleanup
selected `SensorManager.unregisterListener(SensorListener)`, the obsolete
interface, instead of `SensorEventListener`. Cleanup now passes each Sensor as
the second argument, making the correct overload unambiguous. A regression test
checks both fallback sensors are unregistered and repeated stop is harmless.

A separate root Back test reached SDL teardown and a native `hwuiTask` destroyed
mutex crash. Android 16's predictive Back can bypass the old key handler.
`navapp/android_back.py` registers `OnBackInvokedCallback` on API 33+ and dispatches
Back into the existing Python screen/task handler. This follows Android's
[supported Back API](https://developer.android.com/guide/navigation/custom-back/predictive-back-gesture).

PyJNIus overload selection is documented in its
[API reference](https://pyjnius.readthedocs.io/en/1.7.0/api.html).

The emulator also showed a System UI not responding dialog during cold boot.
That is separate from the confirmed compass cleanup crash. ARM64 translation
and software graphics on this emulator make startup slow.

**Unresolved:** the latest APK also showed an input-dispatch timeout when tapped
during slow startup (`Waited 5002ms for MotionEvent`). Choosing Wait recovered;
subsequent navigation and lifecycle checks worked. Do not interpret the successful
checks as proof that cold-start performance is release-ready. Validate on a native
ARM64 phone; use a native x86_64 build if further emulator performance work is needed.

## Android checks

- Android 16 emulator, x86_64 image running ARM64 translation.
- Simulated Takoradi GPS updates and restored 1.03 km navigation session work.
- Settings import reads the staged fixture and reports completion in the UI.
- Back from Settings returns to Search; root Back backgrounds the task. Resume
  retains the same process and displays the map, without a native crash.
- Sensor-service records confirm compass unregister on pause and re-register
  on resume. Physical compass accuracy remains a real-phone check.
- Follow rotation and North up render correctly; drag/Follow controls respond.
- Removed MapView's redundant inner stencil inside the rotation wrapper. The
  Android map now preserves the title/distance header above its clipped viewport
  (`bin/final-map.png`).

## Release gates still requiring external validation

- Firebase is configured and the installed emulator has sync enabled. Fresh
  installs keep cloud sync disabled until the user enables it.
- Real-phone GPS, permission denial/recovery, compass accuracy, connectivity loss
  and physical off-route rerouting.
- Real Java-data export: the original Java app is not installed on this emulator.
- Back up the newly created release signing key/password. Select a production
  service plan for routing, geocoding and map tiles before broad distribution.

The original Java project remains until replacement validation is complete.

## Signed-release Pixel 9 Pro checks — 2026-11-19

- Installed signed release on Pixel_9_Pro, emulator-5554 (fresh app installation).
- All 35 unit/regression tests passed again.
- Granted precise/coarse location through ADB; simulated GPS 4.9015,-1.7558
  appeared correctly. This does not validate the interactive permission flow.
- Coordinate destination 4.8977,-1.7550 returned a 1.03 km / about 2 minute
  route; map tiles, rotated map, route and destination marker rendered.
- Two Back presses returned to the launcher; reopening retained PID 6589.
  Crash buffer contained an earlier Google Play services failure, no NavApp crash.
- Screenshot: bin/pixel-current.png.
- Remaining: signed-release permission denial/recovery, rerouting, offline
  recovery, cloud sync and import UI checks; physical-device validation and
  real legacy-data migration remain outstanding. No application source changes
  were made during this test pass.

## Dual ARM release — 2026-11-19

- Physical phone reports armeabi-v7a,armeabi; the previous ARM64-only APK
  failed with INSTALL_FAILED_NO_MATCHING_ABIS.
- buildozer.spec now builds arm64-v8a and armeabi-v7a. Full WSL release build
  completed successfully; log: bin/build-dual-arm.log.
- Signed APK: bin/navapppython-1.0.0-arm64-v8a_armeabi-v7a-release.apk.
- SHA-256: 531ec1c1b1f3f86ceafc4e5725deda6247817e8a5a500d7d346050b1e3d91926.
- ZIP integrity and both native ABI directories verified. Existing release key
  used; v2/v3 signatures verified by sign_release.ps1.
- All 35 automated tests passed again.
- Installation attempt could not proceed because the physical phone disconnected
  from ADB during the build. Physical-device startup remains unverified.
- Follow-up: phone reconnected; dual-architecture signed APK installed successfully
  and launched on the physical 32-bit ARM device. Process 15096 remained foreground.
  Map tile requests timed out connecting to tile.openstreetmap.org; full online
  map/navigation validation is therefore not yet complete.

## UI release — 2026-11-19

- bin/navapp-ui-release.apk supports arm64-v8a and armeabi-v7a.
- SHA256 DBA733552123DEB1A06CA4579AFDB6D09BF6298E3492DD660370F5E1E6869E1C.
- Release signing v2/v3 and ZIP alignment verified; installed on Pixel 9 emulator.
- 37 tests and expanded UI smoke pass. Preview does not create a session until
  Start navigation. Theme, units, suggestions and existing features checked.
- Android layout inspected; physical-device UI validation still pending.
- OSM tile connection failures remain an environment/service limitation.

## Simple Java-style UI — 2026-11-20
- HOME / ROUTE / MENU implemented; Places, History and Settings under MENU.
- Floating toolbar, draggable sheet and obsolete Explore UI removed.
- 37 automated tests and updated UI smoke pass.
- Signed dual-ARM APK installed on Pixel_9_Pro. Home, route rendering, menu,
  subpages and Back exercised; screenshots bin/simple-*.png.
- APK bin/navapp-simple-release.apk; SHA256
  36D15A2123A1F0E308BF1059D88F6CFE01D4F66F30EFD2138E84F769D6BF2A3A.

## Current-location address - 2026-11-20
- Added cached, asynchronous reverse geocoding for the first location fix and
  explicit Use current location requests. Coordinates remain the fallback.
- 39 automated tests and UI smoke passed.
- Signed dual-ARM APK installed and launched on Pixel 9 Pro emulator.
- Live lookup displayed John Sarbah Road, New Takoradi, Ghana with reported
  accuracy 5 m. Screenshot: bin/address-home.png.
- Address describes the nearest mapped location; physical-phone accuracy is
  not established by the emulator test.
- APK: bin/navapp-address-release.apk; SHA256:
  797C9710799ADDF9FE7497462701589D1466AE62ADCDA138A358867B0EF8DE1C.

## Short location labels - 2026-11-20
- Reverse lookup uses structured landmark/street/locality fields, excluding
  district, region and country. New cache namespace avoids old full addresses.
- Home hides raw GPS coordinates; Use current location requests a name.
- Saved-place selection keeps its name in the destination input and retains
  exact saved coordinates internally for route requests.
- 41 unit tests and UI smoke pass. Signed dual-ARM APK rebuilt, signature
  verified and installed on Pixel 9 Pro; startup and lookup loading UI checked.
- APK bin/navapp-short-address-release.apk; SHA256
  A56DBC00E6ACF53F96ABDE979613E83234B1F2BCC6CD723C39B9CA1093B72D32.

## Android address provider - 2026-11-20
- Added Android API 33+ asynchronous geocoder with bounded three-second wait,
  cached results and existing online fallback; clear failure/retry text.
- 43 tests and UI smoke pass. Signed dual-ARM APK installed on physical phone.
- Phone Home visibly resolved a short street/locality name. Reported fix accuracy
  was 200 m, so the displayed address must not be treated as exact.
- APK bin/navapp-native-address-release.apk; SHA256
  4A547C0F84E82CC6EB565E2142F0892DD0509BD608E407D7AF123781C6E582DE.
- End-to-end cold lookup latency was not measured.


## Firebase Follow Me - 2026-12-01 (record consolidated 2026-12-02)

- 62 app unit tests, 6 database-rule emulator integration tests and 15 API tests passed.
- Published Realtime Database rules verified live using disposable Firebase users:
  create/join, synthetic movement, pause, revocation, stop and unauthorized access.
  Temporary identities and session were removed.
- Signed dual-ARM APK `bin/navapp-firebase-follow-release.apk` installed/launched on
  Pixel 9; SHA-256 `699C13BF911CC5B81D69D2454ED0D3DE4CD81F6562DA3E2487F95C32742012E1`.
- Desktop UI smoke reached UI_SMOKE_OK but exited with code 1 on shutdown.
- Physical two-phone movement/background/connectivity-loss tests remain pending.
- These are recorded results, not a new test run performed for the README review.
