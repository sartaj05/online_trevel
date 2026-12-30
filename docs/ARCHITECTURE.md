# Roamly architecture

## Request flow

```text
Browser
  -> Flask application factory (app.py)
  -> routes blueprint (travel_app/routes.py)
  -> SQLite request-scoped connection (travel_app/db.py)
  -> Jinja templates + static assets
```

## Application boundaries

- `travel_app/config.py` owns environment-specific settings.
- `travel_app/__init__.py` creates the Flask app, session security, request logging, headers and CLI commands.
- `travel_app/routes.py` owns page routes, JSON endpoints and booking validation.
- `travel_app/db.py` owns SQLite connection lifecycle and seed data.
- `travel_app/schema.sql` is the database contract for destinations and booking requests.
- `travel_app/templates/` contains the shared layout and page views.
- `travel_app/static/` contains CSS, JavaScript and image assets.
- `tests/` exercises the public pages, booking workflow, API and admin authorization.

## Operational configuration

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Flask session signing key; use a unique secret outside development. |
| `ROAMLY_ENV` | `development` or `testing`; defaults to `development`. |
| `ROAMLY_ADMIN_TOKEN` | Required to enable the protected admin booking dashboard/API. |

The SQLite database defaults to `instance/travel.sqlite3`. Use `flask --app app seed-db` to re-run the idempotent destination seed command.

## API surface

- `GET /api/destinations` — list destinations; supports `q`, `category`, `limit` and `page` query parameters.
- `POST /api/admin/bookings/<id>/status` — update a booking status with the `X-Admin-Token` header.
- `GET /health` — verifies that the application and database are available.
- `GET /robots.txt` and `GET /sitemap.xml` — crawler support.
