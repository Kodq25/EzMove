# Deploy the EzMove API on Render

FastAPI already exists in `API/app.py`; Render installs its Python dependencies
and runs Uvicorn. No Android APK or Java build is involved in server deployment.

## Recommended initial deployment

The root `render.yaml` is a Blueprint for **one Free web service without a disk**.
Session storage is temporary; this configuration is intended for a pilot.
No Render resources have been provisioned by this repository change.

1. Commit and push the API, shared Python modules, and `render.yaml` to GitHub.
2. In Render choose **New → Blueprint** and connect the repository/branch.
3. Set `NAVAPI_FIREBASE_PROJECT` to the same Firebase project ID used by the app.
4. Confirm the Free instance plan and deploy; do not add a paid disk.
5. Check `<your-render-url>/health`; expect `status: ok`. `/docs` lists endpoints.

The Blueprint generates `NAVAPI_KEY` privately. Never put that service key in the
APK. Follow Me uses Firebase ID tokens, not this service key. No Firebase client
API key, service-account key, Android signing key or `config.json` is uploaded.
The app's existing Firebase anonymous sign-in must be enabled.
The Blueprint also generates a separate `ADMIN_API_KEY`; use it only from a
trusted admin machine when creating customer accounts. Customer records and
usage use the same temporary SQLite path as sharing in this Free setup, so they
are lost on restart. Configure persistent storage before onboarding customers.

If creating a Web Service manually:

| Setting | Value |
| --- | --- |
| Runtime | Python 3 |
| Root Directory | Leave blank (repository root) |
| Build | `pip install -r API/requirements.lock.txt` |
| Start | `python -m uvicorn API.app:app --host 0.0.0.0 --port $PORT --workers 1 --no-access-log --no-proxy-headers` |
| Health check | `/health` |
| Python version | `PYTHON_VERSION=3.12.12` |
| Service key | `NAVAPI_KEY`: random secret, at least 32 characters |
| Admin key | `ADMIN_API_KEY`: separate random secret, at least 32 characters |
| Firebase project | `NAVAPI_FIREBASE_PROJECT`: your project ID |
| Instance plan | Free (no persistent disk) |
| Sharing DB | `NAVAPI_SHARING_DB=/tmp/sharing.db` |

Keep one worker and one instance with the current SQLite design. Proxy headers
are deliberately not trusted: the source-IP rate limit can be shared among
clients behind Render's proxy. Identity-specific limits still apply. Configure
trusted proxy handling and edge/body-size limits before a larger public rollout.

For Circle safety, set `APP_LINK_DOMAIN` to the public Vercel HTTPS origin,
such as `https://your-site.vercel.app`. Circle share links then open
`/circle/<circle-id>` on that site. Configure MNotify's `MNOTIFY_API_KEY` and
approved `MNOTIFY_SENDER_ID` in Render to send opt-in SMS; numbers outside
Ghana also need an approved `MNOTIFY_INTL_TEMPLATE_ID`. Without those settings,
in-app alerts still work but SMS is not delivered. Circle, trip, sponsored-pin,
and SMS audit records use SQLite; the Free Blueprint's temporary database is
lost when the service restarts.

## Free service caveat

The Blueprint already uses `/tmp/sharing.db` without a disk. Active sessions and rate-limit records
will disappear on restarts/redeploys, and idle spin-down introduces delays.
Generate a new key if a restart ends a session. The first request after idle sleep
now waits up to 90 seconds on a health check before creating or joining a session.
If startup still fails, try again. Session mutations are never automatically retried.
Active-session requests retain an 8-second timeout. This pilot does not promise
uninterrupted sharing. Moving to an external
persistent database is a separate code change; changing the SQLite path to a
PostgreSQL URL will not work.

## Connect the app

After deployment passes checks, set this in the private `PythonApp/config.json`:

```json
"follow_api_url": "https://ezmove-api.onrender.com"
```

Use the base URL only, without `/docs` or `/v1/follow`. Preserve all existing
configuration values. Rebuild/install the APK on both devices and test sharing,
joining, movement, revocation, expiry, network loss and background/resume.

`/health` verifies process liveness, not Firebase or routing-provider readiness.
Follow Me uses the app's existing routing provider. To use the standalone API's
`/v1/routes`, `/v1/geocode` and `/v1/reverse` endpoints, separately configure
`NAVAPI_ROUTING_URL`, `NAVAPI_GEOCODING_URL` and `NAVAPI_USER_AGENT` with permitted
provider details. These are not prerequisites for Follow Me session endpoints.

Validation on 2026-11-30: deployed HTTPS health, real Firebase anonymous identities,
create/join, location updates, pause, revocation, stop and unauthorized access passed.
Temporary test identities and session were deleted. 56 app tests and 15 API tests
passed. A configured, signed APK was built. Physical two-phone movement testing
is still pending. The desktop UI smoke reached UI_SMOKE_OK but returned exit code 1
on shutdown; this is not counted as a clean process-exit pass.

References: [FastAPI deployment](https://render.com/docs/deploy-fastapi),
[free service limits](https://render.com/docs/free),
[persistent disks](https://render.com/docs/disks).
