# Firebase Meet Up and Follow Me private links

Android and web use Firebase Anonymous Authentication and Realtime Database directly.
Neither mode requires Cloud Functions, Render, or a billing-plan upgrade.

## Setup

1. Enable Anonymous Authentication and configure the existing mobile and web Firebase client settings.
2. Deploy `PythonApp/database.rules.json` with `npx firebase-tools deploy --only database --project ezmove-b6da2`.
3. Deploy `web-app` to the existing Vercel site at `https://ezmove-web.vercel.app`.
4. Install the rebuilt Android APK. Choose Meet Up after starting a route, or Follow Me once a fresh location is available. Select a duration and generate a private link.

## Sharing and access

The host generates a cryptographically random 128-bit secret locally, encoded as 22 URL-safe characters.
The link is `https://ezmove-web.vercel.app/join#<secret>`. Its fragment is not sent in HTTP requests.
Keep the whole link private: anyone who receives it can join until it expires or sharing stops.
The Android app accepts either link in the Meet Up or Follow Me dialog and detects its mode automatically. The web viewer pre-fills it and asks the visitor to join.
Opening the link in Android's browser works too; automatic Android app-link interception is not configured.

Authenticated clients can read only an exact invitation, never list invitations. Membership requires the matching secret.
Members can read the host's destination and fresh location, but cannot read the secret or change the host's data.
Stop Following removes membership. Stop Sharing deletes the session and invitation. Expiry is enforced by database rules.
The viewer's GPS is used locally for routing. Joining publishes the calculated route (including its starting point) to the host under `members/<viewer uid>/journey`; other viewers cannot read it. Stop Following deletes the membership and its route.
Location uploads require a recent fix accurate to 50 metres, and pause when the host app is in the background.
Meet Up requires an active route. Automatic arrival keeps sharing until the selected expiry; explicitly ending navigation or stopping sharing ends it. Follow Me requires a fresh location, not an active route; ending your own navigation does not stop live sharing.
Old four-digit PINs and Cloud Functions links are not compatible; create a new private link.

## Verification

Run the app unit tests from `PythonApp` and `tests/firebase_rules_check.py` against the Firebase Database emulator.
`tools/verify_firebase_follow.py --live` uses disposable identities and cleans them up after the explicit live check.

## Meet Up: common-destination routes

New links include the host's actual planned route in `sessions/<uid>/journey`.
Purple shows that route; blue shows the viewer's independently calculated driving route
from their GPS position to the same destination. Host movement does not change the
viewer's destination. Host reroutes update the shared geometry and destination together.
The host route remains visible without viewer GPS; viewer routing requires location permission.
Old sessions without geometry still show their destination; generate a new link to share the route.
Routes are limited to 12,000 points; oversized routes fail explicitly rather than showing a fabricated line.

Web regression tests: `node --test web-app/tests/follow-routes.test.mjs`.

Hosts see connected viewers' calculated routes in orange. Viewer heartbeat expiry hides inactive routes, and destination changes hide routes to the old destination. Viewers upload only when their route changes; failed web uploads retry.

The web viewer accepts fresh approximate locations up to 1 km accuracy for route planning and labels starts above 50 m as approximate. Host live-location uploads keep the original 50 m quality gate. Location denial remains visible with a retry control and guidance to use Safari or Chrome.

## Follow Me: route to the host

A Follow Me session stores `meta.mode = "follow_me"` and starts with a fresh host location. The host does not need a planned route. Viewers route to the host's latest location, not a fixed meeting point; the host can see their calculated routes. The host's own planned route is not shared in this mode.

After the host moves at least 30 metres, viewers can request a replacement route, with at least 10 seconds between requests. A host location older than 20 seconds pauses guidance until a fresh update arrives. Updates pause when the host app is in the background. Both modes use the existing driving routing service.

Sessions without a mode remain Meet Up for compatibility. The mode is immutable during a session. Both modes retain private links, anonymous ownership, expiry, revocation, and membership access checks.
