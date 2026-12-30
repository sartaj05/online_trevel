# Roamly — travel booking project

Roamly is a modern Flask + SQLite refresh of the original static travel website. It keeps the original travel imagery but adds a maintainable application structure, responsive UI, data-driven destination pages and a working booking-request flow.

## What changed

- Flask application factory with a clean `travel_app` package.
- SQLite schema with seeded destinations and persisted booking requests.
- Shared Jinja layout for navigation, footer, flash messages and accessibility helpers.
- Responsive destinations catalogue with client-side search and category filtering.
- Server-side validation for booking requests, including date, email, phone and traveller limits.
- JSON endpoints at `/api/destinations` and `/health` for future frontend/API integration.
- Automated tests for the home page, API, invalid submissions and successful persistence.

## Run locally

PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:FLASK_APP = "app.py"
flask run --debug
```

Open `http://127.0.0.1:5000/` in a browser.

## Run tests

```powershell
python -m unittest discover -s tests -v
```

The SQLite database is created automatically in `instance/travel.sqlite3` on first start. Set a production `SECRET_KEY` environment variable before deploying.

For the application structure, environment variables, API routes and admin configuration, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/API.md](docs/API.md).

To enable the protected booking dashboard locally:

```powershell
$env:ROAMLY_ADMIN_TOKEN = "replace-with-a-local-token"
flask --app app run --debug
```

Send that token as the `X-Admin-Token` header when calling `/admin/bookings` or the admin status API.

Run the full local verification flow with `powershell -ExecutionPolicy Bypass -File scripts/verify.ps1`. Set `ROAMLY_APP_VERSION` to override the version reported by `/health`.

The original files remain inside `travel project/` as a reference. The maintained application entry point is now `app.py`.
