# EzMove customer API portal source

Static HTML, CSS, and JavaScript for customer API-key and usage management. No build step is required.

The production Vercel deployment serves this portal at `/api-portal/` from
`web-app/portal/`, alongside the Follow viewer and admin portal. Keep those
static files in sync when changing this source.

For deployment and the admin PIN environment variables, see
[`web-app/README.md`](../web-app/README.md).

## Standalone deployment (optional)

1. Set `EZMOVE_API_BASE_URL` in `config.js` to the public HTTPS origin of the FastAPI service.
2. Import the repository into Vercel and set the project **Root Directory** to `web-ui`.
3. Deploy the static site. Add its exact HTTPS origin to the API's `NAVAPI_VERCEL_URL`, or include it in `NAVAPI_CORS_ORIGINS`.
4. Set `ADMIN_API_KEY` on the API service before creating customer accounts. Keep it in the server's secret settings and send customer keys to customers through a private channel.

The API must allow the portal origin through CORS. Requests use `X-API-Key`; the customer key is kept in browser `localStorage` and removed when the customer signs out or the API rejects it. HTTPS is required for production.

To create an account, call `POST /v1/admin/customers` with the `X-Admin-API-Key` header and a JSON body such as `{"name":"Swift Delivery Ltd","contact_email":"ops@example.com","tier":"free"}`. The response includes `initial_key` once. The API administrator should send that value securely to the customer.

The API's SQLite database must be persistent for production use. Render's current `/tmp` configuration loses customers, API keys, and usage when the service restarts; configure `NAVAPI_DATABASE` to a persistent SQLite path or use a managed database before relying on the portal.
