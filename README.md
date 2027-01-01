# Roamly — travel booking project

Roamly is a modern FastAPI + SQLite refresh of the original static travel website. It keeps the original travel imagery but adds a maintainable application structure, responsive UI, data-driven destination pages and a working booking-request flow.

## What changed

- FastAPI application factory with automatic OpenAPI documentation.
- SQLite schema with seeded destinations and persisted booking requests.
- Hybrid provider layer: curated SQLite fallback plus optional live weather, place search and nearby-attraction APIs.
- Shared Jinja layout for navigation, footer, flash messages and accessibility helpers.
- Responsive destinations catalogue with client-side search and category filtering.
- Server-side validation for booking requests, including date, email, phone and traveller limits.
- JSON endpoints at `/api/destinations` and `/health` for future frontend/API integration.
- Automated tests for the home page, API, invalid submissions and successful persistence.
- Searchable booking destination picker with graceful local fallback when external providers are disabled.
- Recent destination-news lookup with cached headlines and visible restriction/hazard signals.

## Run locally

PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
uvicorn app:app --reload --port 8000
```

Open `http://127.0.0.1:8000/` in a browser. Interactive API docs are available at `/docs`, including the typed `/api/v2` endpoints.

## Run tests

```powershell
python -m unittest discover -s tests -v
```

The SQLite database is created automatically in `instance/travel.sqlite3` on first start. Set a production `SECRET_KEY` environment variable before deploying.

## Optional live providers

The application keeps its curated destination catalogue locally and enriches destination pages through FastAPI when providers are configured. Provider keys stay on the server and are never sent to browser JavaScript.

- Open-Meteo provides destination forecasts when `ROAMLY_WEATHER_PROVIDER_ENABLED=1`.
- OpenTripMap adds nearby attractions when `OPENTRIPMAP_API_KEY` is set.
- Google Places adds external place search when `GOOGLE_PLACES_API_KEY` is set.
- GDELT provides recent destination headlines by default when `ROAMLY_NEWS_PROVIDER_ENABLED=1`.

All external responses are cached in SQLite and the UI falls back to the local catalogue when a provider is unavailable. News safety labels are signals from recent headlines, not official travel advisories. See [docs/API.md](docs/API.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the endpoint and configuration details.

Administrators can manage the catalogue without editing seed code through the protected v2 endpoints. Send `X-Admin-Token` to `PUT /api/v2/admin/destinations/{slug}` and use `GET /api/v2/admin/destinations` to review managed records.

For the application structure, environment variables, API routes and admin configuration, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/API.md](docs/API.md).

To enable the protected booking dashboard locally:

```powershell
$env:ROAMLY_ADMIN_TOKEN = "replace-with-a-local-token"
uvicorn app:app --reload --port 8000
```

Send that token as the `X-Admin-Token` header when calling `/admin/bookings` or the admin status API.

Run the full local verification flow with `powershell -ExecutionPolicy Bypass -File scripts/verify.ps1`. Set `ROAMLY_APP_VERSION` to override the version reported by `/health`.

The original files remain inside `travel project/` as a reference. The maintained application entry point is now `app.py`.

## Deploy publicly

The repository includes a production container and Compose stack. Public deployments must provide a strong `SECRET_KEY`, an `ROAMLY_ADMIN_TOKEN` with at least 16 characters, and explicit `ROAMLY_ALLOWED_HOSTS`; the application fails fast when production secrets or trusted hosts are missing. Use `.env.production.example` as the deployment checklist, but store the real values in your host's secret manager.

```powershell
$env:SECRET_KEY = "generate-a-random-secret-of-at-least-32-characters"
$env:ROAMLY_ADMIN_TOKEN = "generate-a-private-admin-token"
docker compose up --build -d
```

The service listens on `http://localhost:8000` and stores SQLite data in the persistent `roamly-instance` volume. Put the container behind an HTTPS reverse proxy before sharing it publicly, set `ROAMLY_SECURE_COOKIES=1`, and keep provider keys server-side. The container health check uses `/health/ready`.

Create a consistent SQLite backup before maintenance with `python scripts/backup_db.py --database instance/travel.sqlite3 --output backups`.

After deployment, run `python scripts/smoke.py --base-url https://your-domain.example` to verify the homepage, database readiness and native v2 metadata endpoint.

For a managed platform, deploy the included `Dockerfile`, expose the platform-provided `PORT`, and configure the same environment variables in the platform secret manager. Do not commit `.env` files or provider credentials.
