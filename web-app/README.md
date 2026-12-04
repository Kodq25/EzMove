# EzMove web portals and Follow viewer

The `web-app` directory is the public Vercel web service. It contains the
Follow viewer, customer API portal, and PIN-gated administrator portal.

## Deploying the web viewer

The repository-root `vercel.json` deploys the static viewer from `web-app` as
the public `web` service. The service rewrites `/join` (and older
`/join/<session_id>` URLs) to `join.html`, `/circle/<circle_id>` to the circle join page, `/api-portal/` to the
customer key dashboard, and `/admin` to the admin portal. Meet Up and Follow Me use
Firebase directly; Circles and the API portals still use the FastAPI service.

1. Import the repository into Vercel and keep the project root directory at the
   repository root.
2. Fill in `firebase-config.js` with the Firebase Web App `apiKey` and `appId`
   from Firebase Console > Project settings > Your apps. The other fields are
   prefilled for this Firebase project. These are public client settings; never
   put a service-account key in the file.
3. Enable Firebase Anonymous sign-in and deploy the Realtime Database rules and
   private-link setup described in `../PythonApp/FIREBASE_FOLLOW.md`. Follow Me
   uses direct database access and does not require Cloud Functions.
4. Set `APP_LINK_DOMAIN` in Render to the same public Vercel HTTPS origin. Circle links
   then open `/circle/<circle_id>`. Redeploy Render after changing either value.
5. For Circles, set `circles_api_url` in the private `PythonApp/config.json` to
   the Render API origin. Follow Me no longer uses `follow_api_url` or Render.

## Admin portal setup

The Follow page includes an **Administrator access** link. It opens `/admin`,
where the admin enters a PIN. A same-origin Vercel Function checks the PIN,
sets a short-lived HTTP-only session cookie, and proxies customer management
requests to the FastAPI admin endpoints. The browser never receives the API's
master admin key.

In Vercel Project Settings → Environment Variables, add these values for the
Production environment (and Preview only if you want admin access on previews):

| Variable | Value |
| --- | --- |
| `ADMIN_PORTAL_PIN` | A long, private PIN/passphrase you choose; use at least 16 random characters. |
| `ADMIN_PORTAL_SESSION_SECRET` | A separate random secret of at least 32 characters for signing admin sessions. |
| `EZMOVE_ADMIN_API_KEY` | The value of Render's `ADMIN_API_KEY`. This stays server-side in Vercel. |
| `EZMOVE_API_BASE_URL` | The FastAPI service origin, such as `https://ezmove-api.onrender.com`. |

After setting the variables, redeploy the Vercel project so the function receives
them. The admin session expires after four hours. The PIN is not stored in the
browser. The Vercel function has a best-effort per-instance PIN attempt limit;
the PIN should be high entropy and kept private.

Deploy the updated FastAPI service and Render Blueprint before using the portal.
Render provisions a separate `ADMIN_API_KEY`; copy its value into Vercel's
`EZMOVE_ADMIN_API_KEY`. The key must match exactly. Keep both values private.

The **Customer API portal** link opens `/api-portal/`. It uses the customer's
API key directly with FastAPI, so configure Render's `NAVAPI_VERCEL_URL` (or
`NAVAPI_CORS_ORIGINS`) to include this site's exact HTTPS origin.

This setup puts the Follow viewer on Vercel and its session data on Firebase.
The separate Circle and API portal features still use the FastAPI service on
Render.

The browser asks permission before sharing GPS and sends accepted fixes every
five seconds while the page is open. Leaflet uses OpenStreetMap tiles; OSRM
provides driving route estimates without live traffic or spoken directions.

## Circle safety and SMS setup

The mobile app's Circle panel can create or join a no-login circle, opt in to
SMS alerts, check in during a trip, acknowledge SOS alerts, and claim/manage a
sponsored pin. Someone with a circle link can join from `/circle/<id>` in a
browser using the 4-digit PIN. The web page receives live alerts while open;
the FastAPI service sends SMS only to members who opted in and only when the
MNotify credentials are configured. Circle and trip locations are retained
until the circle expires. The included Free Render setup uses temporary storage,
so records can be lost when Render restarts the service.

In Render, configure `MNOTIFY_API_KEY` and the approved `MNOTIFY_SENDER_ID`.
MNotify Quick SMS accepts local-country numbers; other countries require an
approved `MNOTIFY_INTL_TEMPLATE_ID`. See the
[MNotify BMS SMS documentation](https://readthedocs.mnotify.com/) for current
API requirements. `MNOTIFY_BASE_URL` defaults to
`https://api.mnotify.com/api`.

## Sharing modes

Meet Up shows the host's planned route and calculates the viewer's route to the same destination. Follow Me calculates a route to the host's moving live location without requiring the host to start a route. The link carries access to the session; its Firebase metadata determines the mode automatically. Existing sessions without mode metadata use Meet Up. See `../PythonApp/FIREBASE_FOLLOW.md` for location freshness, rerouting, and access rules.
