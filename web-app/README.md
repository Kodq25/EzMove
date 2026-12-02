# EzMove web portals and Follow viewer

The `web-app` directory is the public Vercel web service. It contains the
Follow viewer, customer API portal, and PIN-gated administrator portal.

## Deploying the web viewer

The repository-root `vercel.json` deploys the static viewer from `web-app` as
the public `web` service. The service rewrites `/join/<session_id>` to
`join.html`, `/circle/<circle_id>` to the circle join page, `/api-portal/` to the
customer key dashboard, and `/admin` to the admin portal. The Follow viewer,
circle join page, and customer API portal call the FastAPI service at
`https://ezmove-api.onrender.com`.

1. Import the repository into Vercel and keep the project root directory at the
   repository root.
2. In the Render API environment, set `NAVAPI_VERCEL_URL` to the Vercel site's
   public HTTPS origin, such as `https://ezmove.vercel.app`. The API adds that
   origin to its CORS allowlist.
3. Set `APP_LINK_DOMAIN` to the same public Vercel HTTPS origin. Circle links
   then open `/circle/<circle_id>`. Redeploy Render after changing either value.
4. Keep `NAVAPI_KEY` and `NAVAPI_FIREBASE_PROJECT` configured in Render. Keep
   `follow_api_url` in the private `PythonApp/config.json` pointed at the Render
   API origin, and retain the existing Firebase app configuration.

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

This setup puts the web viewer on Vercel and leaves the stateful API on Render.
The API currently uses SQLite and an in-process WebSocket broadcast manager;
keeping them together on Render avoids splitting that state across Vercel
function instances. Render's temporary storage can still lose sessions on a
service restart.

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
