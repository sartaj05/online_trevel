# Roamly architecture

## Request flow

```text
Browser
  -> FastAPI application factory (app.py)
  -> FastAPI-compatible route registry (travel_app/routes.py)
  -> SQLite request-scoped connection (travel_app/db.py)
  -> Jinja templates + static assets
```

## Application boundaries

- `travel_app/config.py` owns environment-specific settings.
- `travel_app/fastapi_app.py` creates the FastAPI app, session security, request logging, headers and exception handlers.
- `travel_app/api_v2.py` contains typed native FastAPI endpoints and Pydantic contracts.
- `travel_app/schemas.py` defines request/response models used by the v2 API and OpenAPI.
- `travel_app/routes.py` owns page routes, JSON endpoints and booking validation.
- `travel_app/db.py` owns SQLite connection lifecycle and seed data.
- `travel_app/schema.sql` is the database contract for destinations and booking requests.
- `travel_app/templates/` contains the shared layout and page views.
- `travel_app/static/` contains CSS, JavaScript and image assets.
- `tests/` exercises the public pages, booking workflow, API and admin authorization.

## Operational configuration

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Session signing key; use a unique secret outside development. |
| `ROAMLY_ENV` | `development` or `testing`; defaults to `development`. |
| `ROAMLY_ADMIN_TOKEN` | Required to enable the protected admin booking dashboard/API. |
| `ROAMLY_CORS_ORIGINS` | Optional comma-separated browser origins allowed by CORS. |
| `ROAMLY_RATE_LIMIT_PER_MINUTE` | Optional API quota per client/path; defaults to `120`. |

The SQLite database defaults to `instance/travel.sqlite3` and is initialized automatically when Uvicorn starts the app. FastAPI's interactive documentation is available at `/docs`.

## API surface

- `GET /api/destinations` — list destinations; supports `q`, `category`, `limit` and `page` query parameters.
- `POST /api/admin/bookings/<id>/status` — update a booking status with the `X-Admin-Token` header.
- `GET /health` — verifies that the application and database are available.
- `GET /robots.txt` and `GET /sitemap.xml` — crawler support.
