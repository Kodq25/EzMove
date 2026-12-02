# Deploy the EzMove API on Render

FastAPI already exists in `API/app.py`; Render installs its Python dependencies
and runs Uvicorn. No Android APK or Java build is involved in server deployment.

## Recommended initial deployment

The root `render.yaml` is a Blueprint for **one Free web service without a disk**.
Session storage is temporary; this configuration is intended for a pilot.
No Render resources have been provisioned by this repository change.

1. Commit and push the API, shared Python modules, and `render.yaml` to GitHub.
2. In Render choose **New → Blueprint** and connect the repository/branch.
3. Confirm the Free instance plan and deploy; do not add a paid disk.
4. Check `<your-render-url>/health`; expect `status: ok`. `/docs` lists endpoints.

The Blueprint generates `NAVAPI_KEY` privately. Never put that service key in the
APK. No Firebase client API key, service-account key, Android signing key or
`config.json` is uploaded to this service.
The Blueprint also generates a separate `ADMIN_API_KEY`; use it only from a
trusted admin machine when creating customer accounts. Customer records and
usage use temporary SQLite storage in this Free setup, so they are lost on
restart. Configure persistent storage before onboarding customers.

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
| Instance plan | Free (no persistent disk) |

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

The Blueprint uses temporary SQLite storage at `/tmp/ezmove.db`; customer,
circle, trip, sponsored-pin, and SMS audit records can be lost on restarts or
redeploys. This Render service does not host Follow Me sessions.

`/health` verifies process liveness, not routing-provider readiness. To use the
standalone API's `/v1/routes`, `/v1/geocode` and `/v1/reverse` endpoints, configure
`NAVAPI_ROUTING_URL`, `NAVAPI_GEOCODING_URL` and `NAVAPI_USER_AGENT` with permitted
provider details.

References: [FastAPI deployment](https://render.com/docs/deploy-fastapi),
[free service limits](https://render.com/docs/free),
[persistent disks](https://render.com/docs/disks).
