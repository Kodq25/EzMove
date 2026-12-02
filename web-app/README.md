# EzMove Follow web viewer

Static PIN-gated follower page for the EzMove FastAPI link-sharing endpoints.

## Deploying the web viewer

The repository-root `vercel.json` deploys the static viewer from `web-app` as
the public `web` service. Its service-level rewrite maps `/join/<session_id>` to
`join.html`. The browser calls the existing FastAPI deployment at
`https://ezmove-api.onrender.com`.

1. Import the repository into Vercel and keep the project root directory at the
   repository root.
2. In the Render API environment, set `NAVAPI_VERCEL_URL` to the Vercel site's
   public HTTPS origin, such as `https://ezmove.vercel.app`. The API adds that
   origin to its CORS allowlist.
3. Keep `NAVAPI_KEY` and `NAVAPI_FIREBASE_PROJECT` configured in Render. Keep
   `follow_api_url` in the private `PythonApp/config.json` pointed at the Render
   API origin, and retain the existing Firebase app configuration.

This setup puts the web viewer on Vercel and leaves the stateful API on Render.
The API currently uses SQLite and an in-process WebSocket broadcast manager;
keeping them together on Render avoids splitting that state across Vercel
function instances. Render's temporary storage can still lose sessions on a
service restart.

The browser asks permission before sharing GPS and sends accepted fixes every
five seconds while the page is open. Leaflet uses OpenStreetMap tiles; OSRM
provides driving route estimates without live traffic or spoken directions.
