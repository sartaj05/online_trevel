# Changelog

## Unreleased

- Migrated the runtime from Flask to FastAPI/Uvicorn while keeping the responsive Jinja UI, SQLite workflows and API contracts intact.
- Added the latest responsive UI/UX pass across navigation, hero, filters, saved trips, booking, reviews, gallery and admin views.
- Added versioned destination APIs, OpenAPI discovery, review/contact APIs, admin analytics, CSV exports and idempotent bookings.
- Added Docker health checks, database schema tracking, backup CLI support, Ruff linting, coverage reporting and responsive QA documentation.

## 0.2.0

- Added the Flask + SQLite application foundation, destination catalogue, booking workflow, admin dashboard, tests and CI.

## 0.1.0

- Original static travel website with destination, gallery, blog and booking pages.
