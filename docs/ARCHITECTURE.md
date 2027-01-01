# Roamly architecture

## Request flow

```text
Browser
  -> FastAPI application factory (app.py)
  -> page routes or typed v2 API
  -> provider service layer (optional external APIs + SQLite cache)
  -> SQLite or PostgreSQL request-scoped connection (travel_app/db.py)
  -> Jinja templates + static assets
```

## Application boundaries

- `travel_app/config.py` owns environment-specific settings.
- `travel_app/fastapi_app.py` creates the FastAPI app, session security, request logging, headers and exception handlers.
- `travel_app/api_v2.py` contains typed native FastAPI endpoints and Pydantic contracts.
- `travel_app/schemas.py` defines request/response models used by the v2 API and OpenAPI.
- `travel_app/routes.py` owns page routes, JSON endpoints and booking validation.
- `travel_app/db.py` owns SQLite connection lifecycle and seed data.
- `travel_app/providers/` normalizes Open-Meteo, OpenTripMap and Google Places responses.
- `provider_cache` stores external JSON responses so provider outages do not break the catalogue.
- Protected v2 admin endpoints manage destination records without changing Python seed data.
- `travel_app/schema.sql` is the database contract for destinations and booking requests.
- `travel_app/templates/` contains the shared layout and page views.
- `travel_app/static/` contains CSS, JavaScript and image assets.
- `tests/` exercises the public pages, booking workflow, API and admin authorization.

## Operational configuration

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Session signing key; use a unique secret outside development. |
| `ROAMLY_CONTACT_EMAIL` | Public contact address shown on the site; required as a real address in production. |
| `ROAMLY_ENV` | `development` or `testing`; defaults to `development`. |
| `ROAMLY_ADMIN_TOKEN` | Required to enable the protected admin booking dashboard/API. |
| `ROAMLY_DATABASE_URL` | Optional PostgreSQL connection URL. Leave empty to use the default SQLite database. |
| `ROAMLY_CORS_ORIGINS` | Optional comma-separated browser origins allowed by CORS. |
| `ROAMLY_RATE_LIMIT_PER_MINUTE` | Optional API quota per client/path; defaults to `120`. |
| `ROAMLY_PROVIDER_TIMEOUT_SECONDS` | External provider timeout; defaults to `5`. |
| `ROAMLY_PROVIDER_CACHE_TTL_SECONDS` | Freshness window for provider cache; defaults to `1800`. |
| `ROAMLY_NEWS_PROVIDER_ENABLED` | Enables recent destination-news lookup; defaults to `1`. |
| `ROAMLY_NEWS_PROVIDER_BASE_URL` | News provider endpoint; defaults to the public GDELT DOC API. |
| `ROAMLY_NEWS_PROVIDER_TIMESPAN_DAYS` | Recent-news window; defaults to `7` days. |
| `ROAMLY_NEWS_PROVIDER_MAX_RECORDS` | Maximum headlines per lookup; defaults to `6`. |
| `ROAMLY_EMAIL_ENABLED` | Enables SMTP booking/contact notifications; defaults to `0`. |
| `ROAMLY_SMTP_HOST` / `ROAMLY_SMTP_PORT` | SMTP server and port. |
| `ROAMLY_SMTP_USERNAME` / `ROAMLY_SMTP_PASSWORD` | Server-side SMTP credentials. |
| `ROAMLY_SMTP_STARTTLS` | Uses STARTTLS when set to `1`; set to `0` for an SSL SMTP service. |
| `ROAMLY_EMAIL_FROM` | Verified sender address. |
| `ROAMLY_EMAIL_TO` | Admin recipient for new booking/contact notifications. |
| `ROAMLY_EMAIL_TIMEOUT_SECONDS` | SMTP connection timeout; defaults to `10`. |
| `ROAMLY_RAZORPAY_ENABLED` | Enables Razorpay checkout; defaults to `0`. |
| `ROAMLY_RAZORPAY_KEY_ID` | Public Razorpay key ID sent to Checkout. |
| `ROAMLY_RAZORPAY_KEY_SECRET` | Server-only Razorpay secret used for order auth and signature verification. |
| `ROAMLY_RAZORPAY_WEBHOOK_ENABLED` | Enables signed Razorpay webhook processing; defaults to `0`. |
| `ROAMLY_RAZORPAY_WEBHOOK_SECRET` | Separate server-only secret used for Razorpay webhook HMAC verification. |
| `ROAMLY_RAZORPAY_API_BASE_URL` | Razorpay API base URL; defaults to `https://api.razorpay.com/v1`. |
| `ROAMLY_RAZORPAY_CURRENCY` | Payment currency; defaults to `INR`. |
| `ROAMLY_RAZORPAY_TIMEOUT_SECONDS` | Razorpay API timeout; defaults to `10`. |
| `ROAMLY_WEATHER_PROVIDER_ENABLED` | Enables Open-Meteo weather; defaults to `1`. |
| `OPENTRIPMAP_API_KEY` | Optional server-only key for nearby attractions. |
| `GOOGLE_PLACES_API_KEY` | Optional server-only key for external place search. |

The SQLite database defaults to `instance/travel.sqlite3` and is initialized automatically when Uvicorn starts the app. Set `ROAMLY_DATABASE_URL` to switch to PostgreSQL; the same schema and API are initialized there. FastAPI's interactive documentation is available at `/docs`.

For a higher-traffic deployment, install the dependencies from `requirements.txt`, create an empty PostgreSQL database, migrate the existing SQLite data, and then restart with the PostgreSQL URL:

```powershell
python scripts/migrate_sqlite_to_postgres.py --sqlite instance/travel.sqlite3 --postgres-url "postgresql://roamly:<password>@<host>:5432/roamly"
$env:ROAMLY_DATABASE_URL = "postgresql://roamly:<password>@<host>:5432/roamly"
uvicorn app:app --host 0.0.0.0 --port 8000
```

The migration intentionally refuses a non-empty PostgreSQL target. Take a verified SQLite backup first, keep the original database unchanged during the migration, and validate the booking/admin/payment flows before switching traffic. Use PostgreSQL-native backups such as `pg_dump` after the cutover; `scripts/backup_db.py` is for SQLite only.

## Public deployment baseline

`Dockerfile` runs the app in production mode on the platform `PORT` (8000 locally). Production startup requires a 32-character `SECRET_KEY` and an `ROAMLY_ADMIN_TOKEN` of at least 16 characters. `compose.yaml` mounts `/app/instance` to a named volume so the SQLite database survives container restarts. Use an HTTPS reverse proxy or managed TLS termination, configure secure cookies, and store all secrets in the deployment platform rather than in Git.

## API surface

- `GET /api/destinations` — list destinations; supports `q`, `category`, `limit` and `page` query parameters.
- `POST /api/admin/bookings/<id>/status` — update a booking status with the `X-Admin-Token` header.
- `GET /health` — verifies that the application and database are available.
- `GET /health/providers` — reports whether optional provider credentials are configured.
- `GET /robots.txt` and `GET /sitemap.xml` — crawler support.
