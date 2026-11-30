# EzMove Navigation API

Standalone HTTP service; the Android app does not need to be running. Requires
Python 3.12+ and the repository's `PythonApp/navapp` modules, but no Kivy, Java,
Firebase credentials, emulator or mobile app installation.

## Run locally (PowerShell, repository root)

```powershell
python -m venv API/.venv
API/.venv/Scripts/python.exe -m pip install -r API/requirements.lock.txt
$env:NAVAPI_KEY = (& API/.venv/Scripts/python.exe -c "import secrets; print(secrets.token_urlsafe(32))")
./API/start.ps1
```

Keep that PowerShell session open. Visit http://127.0.0.1:8000/docs and use
**Authorize** with your `NAVAPI_KEY`. The server never prints the key. Generate a
persistent secret through your deployment secret manager when deploying.
Docs and `/health` are public; every `/v1` endpoint requires `X-API-Key`.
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
Search uses Nominatim on the server, not Android's native geocoder, so results can
differ from the Android app and do not guarantee an exact building entrance.

Example in another PowerShell session (set the same secret there):
```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/v1/geocode?q=Anaji' -Headers @{'X-API-Key'=$env:NAVAPI_KEY}
```

## Configuration and deployment limits

- `NAVAPI_KEY`: required random server secret, minimum 32 characters.
- `NAVAPI_ROUTING_URL`: HTTPS OSRM-compatible base URL.
- `NAVAPI_GEOCODING_URL`: HTTPS Nominatim-compatible base URL.
- `NAVAPI_USER_AGENT`: identifying application name and contact for providers.

Provider URLs have no public-service defaults. Without configuration, provider-backed
requests return 503; direct coordinate parsing still works. Set both URLs to
permitted hosted or self-hosted services. The public Nominatim service prohibits
API reselling; do not use it as this API's upstream. See
[OSMF's Nominatim policy](https://operations.osmfoundation.org/policies/nominatim/).
Keep visible OpenStreetMap attribution in consuming applications.

This initial version uses **one worker**, one shared key and a process-local limit
of 60 authenticated requests/minute, four in-flight requests and one geocoding
request at a time. Geocoding requests share the existing 1.1-second throttle.
The bounded 1-hour cache stores up to 1,000 lookups in RAM. No private phone data,
GPS sessions or Firebase documents are exposed. Access logging is disabled in the
startup script to avoid logging location queries.

For multi-customer production hosting, add per-client credentials, shared quotas
and cache, HTTPS, request body limits at a reverse proxy, monitoring and key
rotation. Before increasing workers or replicas, implement shared throttling that respects
your provider contract across the whole application. CORS is disabled by default.
This version is locally runnable, not publicly deployed.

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

See [Follow Me setup and validation](FOLLOW_ME.md) for authenticated, expiring
user-to-user location-sharing sessions. This feature uses Firebase identity tokens
and a private server-side SQLite store, independently of the navigation API key.

For Render deployment, see [Render setup](RENDER.md) and the repository-root
`render.yaml`. The provided Blueprint uses the Free plan with temporary session
storage; it does not provision anything until you deploy it through Render.
