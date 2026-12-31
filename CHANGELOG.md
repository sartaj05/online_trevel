# Changelog

## Unreleased

- Migrated the runtime from Flask to FastAPI/Uvicorn while keeping the responsive Jinja UI, SQLite workflows and API contracts intact.
- Added the latest responsive UI/UX pass across navigation, hero, filters, saved trips, booking, reviews, gallery and admin views.
- Added versioned destination APIs, OpenAPI discovery, review/contact APIs, admin analytics, CSV exports and idempotent bookings.
- Added Docker health checks, database schema tracking, backup CLI support, Ruff linting, coverage reporting and responsive QA documentation.
- Added 30 incremental API-backed travel updates: destination coordinates, provider-neutral models, Open-Meteo weather, OpenTripMap attractions, Google Places search, SQLite response caching, stale-cache fallback, searchable booking destinations, live destination insight cards, provider health reporting and contract tests.
- Added 10 catalogue and UX updates: protected destination upsert/list APIs, provider-cache statistics, aggregated insights, one-request detail loading, freshness labels, keyboard-complete destination search, retryable live panels and expanded contract coverage.
- Added 30 platform updates: configured API versioning, v2 cache headers and ETags, browser security headers, operational database indexes, price filters, category discovery, paginated reviews, server-side quotes, typed and idempotent booking creation, audit-aware admin APIs, safer saved-trip rendering, accessible lightbox focus, resilient sharing and clipboard actions, date validation, admin loading feedback and expanded regression coverage.
- Added 10 native FastAPI workflows: newsletter subscription/reactivation, typed review creation, helpful votes, review reports, booking status transitions, contact-message read actions, live homepage counts, theme flash prevention and end-to-end community/admin coverage.
- Added 20 operational and UX updates: review-report lifecycle management, cancellation queues and status actions, subscriber and moderation directories, stale-cache pruning, native admin frontend migration, persistent budget filters, safe comparison rendering, defensive storage access, mobile-nav focus restoration, duplicate-action protection, resilient review reporting, public review v2 migration, safe analytics rendering, standardized admin pagination headers and expanded regression coverage.
- Added 10 platform and experience updates: provider-cache invalidation, bulk catalogue upserts, merged local/external search, pagination headers, destination SEO metadata, service-worker lifecycle cleanup, installable PWA metadata, accessible combobox announcements, compact mobile actions and regression documentation.

## 0.2.0

- Added the Flask + SQLite application foundation, destination catalogue, booking workflow, admin dashboard, tests and CI.

## 0.1.0

- Original static travel website with destination, gallery, blog and booking pages.
