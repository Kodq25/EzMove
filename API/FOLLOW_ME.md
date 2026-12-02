> The Android app now defaults to direct Firebase Realtime Database sharing.
> See [Firebase setup](../PythonApp/FIREBASE_FOLLOW.md). This document describes
> the optional legacy Render/server backend, which remains available.

﻿# Follow Me: backend and Android setup

The existing map-follow button is now **Center**. **Follow Me** is a separate
location-sharing feature. No session is created and no coordinates are uploaded
until the user explicitly chooses Generate Key and accepts the visible notice.

## Server

Install `API/requirements.lock.txt` in the API virtual environment. Set:

- `NAVAPI_KEY`: existing random service API key (required by API startup; never put it in the app).
- `NAVAPI_FIREBASE_PROJECT`: the same Firebase project ID configured in the app.
- `NAVAPI_SHARING_DB`: an absolute path to the server's private SQLite database.

Run the API behind HTTPS, using one worker with a persistent private disk. The
sharing endpoints use **Firebase ID tokens**, not X-API-Key. Verification checks
the token signature, expiration, audience, issuer, subject and authentication time
against Firebase's public certificates. No service-account private key is needed
for token verification. Anonymous sign-in must be enabled in the Firebase project.

This API database is separate from phone storage and Firestore. It contains only
sharing sessions, their membership and the latest host fix. It does not expose
Firestore documents or require changing existing Firestore rules. Do not allow
public access to the database file or put its data in logs/backups unnecessarily.

Set `follow_api_url` in the app's private `PythonApp/config.json` to the HTTPS API
base URL (no `/v1/follow` suffix), then rebuild. Leave it empty until hosting is
ready; the app then shows a setup message and does not attempt sharing. Do not
embed the API's service key. Both phones need internet access to that URL.

## Flow

1. Host: Route → Follow Me → choose 15/30/60 minutes → Generate Key.
2. Host copies the key or opens Android's Share chooser; the user chooses recipient.
3. Follower: Follow Me → enter the key → Enter Key / Follow.
4. Blue marker is the follower; green marker is the latest host location.
5. Host can revoke any follower, or Stop Sharing. Follower can Stop Following.

Keys contain 128 bits of randomness and are stored as SHA-256 hashes server-side.
Keys are case-sensitive. A valid key authorizes an authenticated user to join;
keep it private. Revocation blocks that identity and rotates the key to prevent
reuse of a leaked old key. Already authorized other followers remain connected.
A new host session deletes that host's old session. Session lifetime is 5–120
minutes on the API. There is a maximum of 20 membership records per session.

## Timing and privacy guarantees

- Foreground-only polling every 5 seconds. This is near-real-time, not streaming.
- Fixes worse than 50 m accuracy or older than 20 seconds are rejected/hidden.
- Only the latest fix is stored; old positions are overwritten. Cleanup runs every
  10 seconds and on requests, with SQLite secure deletion enabled.
- On backgrounding, publishing stops and the app attempts to clear the last fix.
- Stop clears local tracking immediately and retries server deletion on failure.
  Once acknowledged, the server denies further reads. Followers may take one poll
  to notice; an offline follower clears its displayed target and route after 20
  seconds. **Instant remote revocation cannot be guaranteed without connectivity.**
- A pending stop's session ID/role is stored privately so a restart can retry it.
  Sharing never automatically resumes after app restart. Keys/target positions are
  not persisted by the sharing controller; Android Clipboard/recipient apps are
  outside this retention boundary.
- Temporary follow routes do not enter saved route/GPS history or cloud sync.
- Follower GPS stays on the follower's device, except requests to its configured
  routing provider needed to compute a route.

Movement of at least max(30 m, target accuracy) triggers a route refresh, with a
20-second cooldown. Existing off-route recovery uses the latest target. GPS/network
loss suspends stale navigation; later fresh locations restore it. Navigation uses
existing **driving** routing, distance and duration estimates. The existing engine
has no maneuver instructions or live traffic, so these are not claimed by the UI.

## API endpoints (Authorization: Bearer Firebase-ID-token)

- POST `/v1/follow/sessions`: `{ "consent": true, "minutes": 30 }`
- POST `/v1/follow/join`: `{ "key": "..." }`
- GET `/v1/follow/sessions/{id}`: host location, expiry; host also sees followers.
- PUT `/v1/follow/sessions/{id}/location`: latitude, longitude, accuracy, captured_at (Unix seconds).
- DELETE `/v1/follow/sessions/{id}/location`: host pauses location availability.
- DELETE `/v1/follow/sessions/{id}`: host stops and removes session and members.
- DELETE `/v1/follow/sessions/{id}/membership`: follower leaves.
- DELETE `/v1/follow/sessions/{id}/followers/{uid}`: host revokes; returns replacement key.

Keys are sent only in JSON bodies. Responses have `Cache-Control: no-store`.
Join attempts: 5/minute/identity. Create: 5/minute/identity. Requests: 90/minute/identity
and 300/minute/source IP before token verification. Use a trusted reverse proxy
configuration; do not trust arbitrary forwarded headers. Configure request-size
limits and TLS at the proxy before public hosting. Horizontal deployment needs a
shared database/limiter rather than this single-server SQLite implementation.

## Validation

- API tests: two simulated identities, host movement, ownership restrictions,
  expiry, stale fixes, consent, key hashing, rate limits and revocation.
- Controller tests: both positions used for routes, movement cooldown, inaccurate
  fixes, disconnection, background pause, stop during session creation, and no
  persistent route/GPS history for dynamic routes.
- Live check passed using two temporary real Firebase anonymous identities:
  verified authentication, join, host movement and stop. Test identities were deleted.
- Desktop UI smoke checks pass. Two-phone end-to-end field testing still requires
  a reachable HTTPS API and configuration on both phones; it has not been completed.

Run from the repository root:

```powershell
API/.venv/Scripts/python.exe -m unittest discover -s API/tests -v
```

Run the Android app's unit tests from `PythonApp` with its normal virtual environment.
