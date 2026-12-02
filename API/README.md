# EzMove Navigation API

Standalone HTTP service; the Android app does not need to be running. Requires
Python 3.12+ and the repository's `PythonApp/navapp` modules, but no Kivy, Java,
emulator or mobile app installation for the navigation endpoints. The optional
server Follow Me endpoints require Firebase Authentication project configuration.

## Run locally (PowerShell, repository root)

```powershell
python -m venv API/.venv
API/.venv/Scripts/python.exe -m pip install -r API/requirements.lock.txt
$env:NAVAPI_KEY = (& API/.venv/Scripts/python.exe -c "import secrets; print(secrets.token_urlsafe(32))")
$env:ADMIN_API_KEY = (& API/.venv/Scripts/python.exe -c "import secrets; print(secrets.token_urlsafe(32))")
./API/start.ps1
```

Keep that PowerShell session open. Visit http://127.0.0.1:8000/docs and use
**Authorize** with your `NAVAPI_KEY`. The server never prints either secret.
`ADMIN_API_KEY` is separate and must only be used for customer administration.
Docs and `/health` are public. Navigation endpoints (`/v1/routes`, `/v1/geocode`,
`/v1/reverse`) require `X-API-Key`. The separate `/v1/follow` endpoints require
a Firebase ID token in `Authorization: Bearer ...`, not that shared key.
Do not embed this shared server secret in a distributed mobile app.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | /health | Process liveness (does not test providers) |
| GET | /v1/geocode?q=Anaji | Resolve destination to latitude/longitude |
| GET | /v1/reverse?latitude=4.9015&longitude=-1.7558 | Short location name |
| POST | /v1/routes | Driving route between two coordinates |

Route body:
```json
{"origin":{"latitude":4.9015,"longitude":-1.7558},"destination":{"latitude":4.895,"longitude":-1.752}}
```

Response contains `distance_meters`, `duration_seconds` and GeoJSON `geometry`.
GeoJSON coordinates are **longitude, latitude**. Routing chooses the shortest of
alternatives returned by the provider, not a guaranteed globally shortest route.
Duration is a provider estimate without live traffic. Clients can request a new
route from their latest position for rerouting; this API does not track devices.
Server search requires a configured Nominatim-compatible provider, not Android's native geocoder, so results can
differ from the Android app and do not guarantee an exact building entrance.

Example in another PowerShell session (set the same secret there):
```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/v1/geocode?q=Anaji' -Headers @{'X-API-Key'=$env:NAVAPI_KEY}
```

## Configuration and deployment limits

- `NAVAPI_KEY`: required random server secret, minimum 32 characters.
- `ADMIN_API_KEY`: required by `API/start.ps1`, separate random admin secret, minimum 32 characters. Admin routes return 503 if it is not set when Uvicorn is run directly.
- `NAVAPI_DATABASE`: SQLite file for customer accounts, keys, and usage. Defaults to the sharing database path; use persistent storage for production.
- `NAVAPI_ROUTING_URL`: HTTPS OSRM-compatible base URL.
- `NAVAPI_GEOCODING_URL`: HTTPS Nominatim-compatible base URL.
- `NAVAPI_USER_AGENT`: identifying application name and contact for providers.

Provider URLs have no public-service defaults. Without configuration, provider-backed
requests return 503; direct coordinate parsing still works. Set both URLs to
permitted hosted or self-hosted services. The public Nominatim service prohibits
API reselling; do not use it as this API's upstream. See
[OSMF's Nominatim policy](https://operations.osmfoundation.org/policies/nominatim/).
Keep visible OpenStreetMap attribution in consuming applications.

Navigation supports per-customer API keys managed through the admin and customer
APIs. Customer keys have a SQLite-backed 60 requests/minute limit; the legacy key
keeps its process-local 60 requests/minute limit. The service uses **one worker**,
four in-flight requests and one geocoding request at a time. Geocoding requests
share the existing 1.1-second throttle.
The bounded 1-hour cache stores up to 1,000 lookups in RAM. No private phone data,
GPS sessions or Firebase documents are exposed. Access logging is disabled in the
startup script to avoid logging location queries.

Customer portal hosting uses the separate static `web-ui/` project. Configure
`NAVAPI_VERCEL_URL` or `NAVAPI_CORS_ORIGINS` with its exact origin. The included
Render Blueprint uses temporary `/tmp` storage; customer accounts and usage will
be lost on restarts until `NAVAPI_DATABASE` points to persistent storage. Before
increasing workers or replicas, use shared throttling across the whole application.
CORS is disabled by default.
The service was deployed at https://ezmove-api.onrender.com and verified on
2026-11-30. Hosting/health alone does not enable search and routing: their provider
URLs still require configuration. No dedicated delivery-management API, webhooks
or per-customer credential system has been implemented.

Errors: 401 invalid key; 422 invalid input; 429 request limit; 503 busy;
502 provider failure or unresolved location (the existing backend currently
reports these through the same error type). Retry 429/503 according to Retry-After.

## Tests

```powershell
API/.venv/Scripts/python.exe -m unittest discover -s API/tests -v
```
Tests use fake providers, not public-service requests. FastAPI integration follows
its [security](https://fastapi.tiangolo.com/reference/security/) and
[testing](https://fastapi.tiangolo.com/tutorial/testing/) documentation.

## Follow Me

The Android app now defaults to [direct Firebase Realtime Database sharing](../PythonApp/FIREBASE_FOLLOW.md);
it does not call Render for Follow Me. The optional [legacy server implementation](FOLLOW_ME.md)
remains available and uses Firebase identity tokens plus server-side SQLite,
independently of the navigation API key.

### Destination links for the web viewer

The optional link flow uses this FastAPI service even when the mobile app's
regular Follow Me transport is Firebase RTDB. Keep `follow_api_url` in the
mobile app's private `config.json` pointed at this API origin. The mobile
controller checks for an active, non-preview navigation route before it asks
the API to create a link. The server stores the destination supplied by that
authenticated request and mirrors later host GPS fixes through the
Firebase-authenticated `POST /v1/follow/internal/host-location` endpoint.

For the web viewer, set `NAVAPI_VERCEL_URL` to the deployed static site's HTTPS
origin. The API automatically adds that origin to its CORS allowlist. Add any
other trusted browser origins to `NAVAPI_CORS_ORIGINS` as a comma-separated
list. The viewer uses this API at `https://ezmove-api.onrender.com`; see the
[Vercel web viewer setup](../web-app/README.md).

Public link endpoints are `POST /v1/follow/verify-pin`, `GET
/v1/follow/session/{id}`, `POST /v1/follow/web/location`, and WebSocket
`/v1/follow/ws/{id}`. The authenticated host can update the shared destination
with `PUT /v1/follow/session/{id}/destination` while navigation changes. A valid PIN returns a short-lived bearer access token;
the viewer uses it for snapshots, WebSocket connection, and location uploads.
This keeps the session ID in the share URL from bypassing the separate PIN.
Link sessions expire after 5–120 minutes, location fixes older than 20 seconds
or above 50 m accuracy are rejected, and one session supports up to 20
participants. Like the existing SQLite sharing store, link sessions on the
provided Free Render setup use temporary storage and disappear on service
restarts.

For Render deployment, see [Render setup](RENDER.md) and the repository-root
`render.yaml`. The provided Blueprint uses the Free plan with temporary session
storage. The deployed service is separate from the Android app and its Firebase
sharing backend.
