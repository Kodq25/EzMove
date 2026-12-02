# Firebase Follow Me

Follow Me now uses **Firebase Realtime Database directly**, with existing
anonymous Firebase Authentication. Render is not contacted by this backend.
Firestore remains separate for saved-place sync. Both devices must install the
new Firebase build; old Render invitation keys cannot be transferred.

## Enable

1. Keep Anonymous sign-in enabled in the existing Firebase project.
2. Set private `PythonApp/config.json`:
   - `follow_backend`: `firebase`
   - `firebase.database_url`: `https://ezmove-b6da2-default-rtdb.firebaseio.com`
   - Preserve the existing Firebase client API key and project ID.
3. In **Realtime Database > Rules** (not Firestore), publish
   `PythonApp/database.rules.json`. The file denies all other Realtime Database
   paths. If this database serves another app, merge its existing rules rather
   than replacing them blindly. Do not retain a permissive root `.read` or
   `.write`: parent grants override the child restrictions.
4. Rebuild/install the APK on both devices, then Route > Follow Me.

The database client API key cannot deploy rules. Publishing requires a Firebase
administrator login. Never put a service-account key or database secret in the APK.
`firebase.json` is provided for administrators who prefer the Firebase CLI:
`firebase deploy --only database --project ezmove-b6da2`.

## Security and lifecycle

- Secure random 128-bit, 22-character invitation keys; no key-list reads.
- Authenticated exact-key lookup; a key holder must join under their own UID.
- Only the host writes locations, rotates keys or ends the session.
- Members cannot read the session secret or other follower records.
- Revocation atomically blocks the UID and replaces the invitation key. Other
  current members remain joined. An expired/old invitation cannot grant access.
- Only the newest fix is stored. Rules reject invalid coordinates, accuracy over
  50 metres, stale or out-of-order writes, and follower reads older than 20 seconds.
- Session expiry is enforced using Firebase server time, even if the app closes.
- The app polls about every 5 seconds. REST does not implement SDK onDisconnect.
  Backgrounding attempts to clear the fix; stale reads are denied after 20 seconds
  if the device disconnects before that write reaches Firebase.
- Stop deletes the session. On process restart the app retries pending cleanup;
  it never silently resumes sharing. Firebase and Render cleanup use separate keys.
- Abandoned expired records may remain stored until the host returns/replaces the
  session or an administrator deletes them. Rules deny follower access but do not
  physically delete data. Automated retention cleanup requires a separate trusted
  scheduled service. Orphan invitations can remain after a failed cleanup but do
  not grant access once the session is stopped, rotated or expired.

## Limits compared with the server

A database rule is not a general request-rate limiter. The previous Render API's
per-IP/per-UID quotas and 20-follower cap are **not replicated** here. One session
per host UID bounds normal host storage, but anonymous identities can be recreated.
128-bit keys and denied enumeration protect against guessing; they do not prevent
billing/bandwidth abuse or a participant creating many anonymous accounts. Keep
keys private, monitor database usage, and add a trusted admission/rate-limit layer
before a large public rollout. Revocation blocks an identity, not a physical person
who obtains a replacement key and signs in under another account.

## Validation

2026-12-01: 62 app unit tests passed. Six integration tests passed against the
checksum-verified official Firebase Realtime Database emulator 4.11.2. These
exercise the actual rules with distinct user identities, not mocked authorization.
The desktop UI smoke reached UI_SMOKE_OK but returned exit code 1 on shutdown;
this is not a clean process-exit pass. The signed `bin/navapp-firebase-follow-release.apk` was installed and launched
on Pixel 9. The 15 legacy API tests also passed. Live database verification passed after rules publication on 2026-12-01;
see the detailed record below. Physical
two-phone movement/background/network-loss tests remain necessary.

Run unit tests from PythonApp: `../.venv/Scripts/python.exe -m unittest discover -s tests -q`.
For rules tests start the official database emulator on 127.0.0.1:9000, then run
`../.venv/Scripts/python.exe tests/firebase_rules_check.py`. The test only uses the
local `demo-ezmove` namespace and resets that namespace between cases.

References:
- https://firebase.google.com/docs/database/rest/auth
- https://firebase.google.com/docs/database/security/rules-conditions
- https://firebase.google.com/docs/database/security/rules-behavior

Live verification completed on 2026-12-01 after rules publication: real Firebase
anonymous users successfully created/joined a session, published and read moving
synthetic locations, paused, revoked a follower, and stopped. Unauthorized access
and revoked-user rejoin were denied. Temporary identities and session were
removed. This verifies the deployed rules and REST client; physical two-phone
movement testing remains pending.
