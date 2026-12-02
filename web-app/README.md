# EzMove Follow web viewer

Static PIN-gated follower page for the EzMove FastAPI link-sharing endpoints.

## Configure and deploy

1. Replace `https://API_DOMAIN` in `join.js` with the deployed API HTTPS origin.
2. Set the backend `NAVAPI_VERCEL_URL` to the deployed site origin, for example `https://ezmove-follow.vercel.app`.
3. Set backend `NAVAPI_CORS_ORIGINS` to that exact site origin.
4. Deploy this folder as a static project on Vercel. The included rewrite maps `/join/<session_id>` to `join.html`.
5. Set `follow_api_url` in `PythonApp/config.json` to the FastAPI origin. Keep Firebase project settings configured as usual; the app uses its Firebase ID token for link creation, host location updates, and deletion.

The browser asks permission before sharing its GPS. It sends accepted fixes every five seconds while the page is open. Leaflet uses OpenStreetMap tiles; OSRM provides driving route estimates. Estimates do not include live traffic or spoken directions.
